"""Service API of the reference app (tests only): it reaches the Medvita Core only through its service APIs."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any
from uuid import UUID

from skeleton.service_api import ServiceAPI, service_method

APP_LABEL = "nutri_reference"

__all__ = ["CouncilInfo", "ReferenceService"]


@dataclass(frozen=True, slots=True)
class CouncilInfo:
    """The council of the actor's professional record: what the Nutri reads to decide what one may prescribe."""

    professional_id: UUID
    council: str
    council_number: str
    council_state: str


class ReferenceService(ServiceAPI):
    """Patients, charts and the actor's council, each read or written by the Medvita Core's own services."""

    app_label = APP_LABEL

    @service_method(read_only=False, since="0.1.0")
    def register_patient(
        self, *, actor: Any, full_name: str, birth_date: date | None = None, sex: str = "unknown", idempotency_key: str
    ) -> UUID:
        """Register a patient in the default registry through ``PatientService.create``.

        Autorização: a do serviço de pacientes (alteração no cadastro padrão).
        Erros: os do serviço de pacientes (NotFound, Forbidden, InvalidInput, Conflict).
        Efeitos: grava o paciente; a mesma chave do mesmo ator devolve o já criado.
        """
        from applications.med_patients.service_api import PatientInput, PatientService

        patient = PatientService().create(
            actor=actor,
            data=PatientInput(full_name=full_name, birth_date=birth_date, sex=sex),
            idempotency_key=idempotency_key,
        )
        return patient.sysid

    @service_method(read_only=False, since="0.1.0")
    def open_chart(self, *, actor: Any, patient_id: UUID, archive_id: UUID | None = None) -> UUID:
        """The chart of the patient in the archive, opened through ``RecordsService.open_chart``.

        Autorização: a do prontuário (alteração no arquivo e leitura do paciente).
        Erros: os do serviço do prontuário (NotFound, Forbidden, InvalidInput).
        Efeitos: cria o prontuário uma vez; repetir devolve o mesmo.
        """
        from applications.med_records.service_api import RecordsService

        return RecordsService().open_chart(actor=actor, patient_id=patient_id, archive_id=archive_id).sysid

    @service_method(read_only=True, since="0.1.0")
    def my_council(self, *, actor: Any) -> CouncilInfo | None:
        """The council of the actor's active professional record, or ``None`` without one.

        Autorização: leitura do consultório, pela agenda (``SchedulingService.my_professional``).
        Erros: nenhum além do contrato.
        Efeitos: nenhum.
        """
        from applications.med_scheduling.service_api import SchedulingService

        professional = SchedulingService().my_professional(actor=actor)
        if professional is None:
            return None
        return CouncilInfo(
            professional.sysid, professional.council, professional.council_number, professional.council_state
        )
