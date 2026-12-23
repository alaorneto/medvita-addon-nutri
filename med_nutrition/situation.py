"""What the "Nutrição" tab says first (#104): where the person is now, in one sentence, and the next step.

Built from what the services already returned: nothing is read, decided or authorized here, and the
texts take no gender from a profile that does not say it.
"""

from __future__ import annotations

from datetime import date
from typing import Any
from uuid import UUID

from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.translation import gettext

from . import comparison
from .clinical_page import chip

# Days before the end of a plan in force when its chip changes from information to attention.
PLAN_ENDING_DAYS = 14


def _day(value: date) -> str:
    return date_format(value, "SHORT_DATE_FORMAT")


def plan_states(plans: Any, today: date) -> dict[UUID, str]:
    """How each plan is read in the list: ``current``, ``future``, ``expired`` or ``superseded`` when finalized,
    else its own status."""
    finalized = [item for item in plans if item.status in ("final", "published")]
    superseded = {item.supersedes_id for item in finalized if item.supersedes_id}
    states = {}
    current = False
    for item in sorted(plans, key=lambda plan: plan.created_at, reverse=True):
        state = item.status
        if item in finalized:
            if item.sysid in superseded:
                state = "superseded"
            elif item.starts_on and item.starts_on > today:
                state = "future"
            elif item.ends_on and item.ends_on < today:
                state = "expired"
            else:
                # The newest plan without an end keeps the older ones without an end out of force.
                state = "superseded" if current else "current"
                current = True
        states[item.sysid] = state
    return states


class Situation:
    """The texts and the actions of the panel at the top of the tab, for one chart."""

    def __init__(
        self,
        *,
        organization_id: UUID,
        chart_id: UUID,
        actor_id: Any,
        today: date,
        writable: bool,
        name: str,
        assessments: Any,
        profile: Any,
        plan: Any,
        pregnancy: Any,
        weighings: Any,
        phase: Any,
        next_phase: Any,
        chips: list[dict[str, str]],
        empty: bool,
    ) -> None:
        self.organization_id, self.chart_id = organization_id, chart_id
        self.today, self.writable, self.name = today, writable, name
        self.standing = comparison.standing(assessments)
        self.draft = next((item for item in assessments if item.status == "draft" and item.author_id == actor_id), None)
        self.profile, self.plan, self.pregnancy, self.weighings = profile, plan, pregnancy, weighings
        self.phase, self.next_phase = phase, next_phase
        self.chips, self.empty = list(chips), empty

    def panel(self) -> dict[str, Any]:
        """The context of ``now-panel.html``."""
        if self.pregnancy is not None and self.pregnancy.gestational_days is not None:
            panel = self._pregnant()
        elif self.empty:
            panel = self._first_visit()
        elif self.phase is not None:
            panel = self._training()
        elif self.standing:
            panel = self._measured()
        else:
            panel = self._unmeasured()
        chips = self.chips + self._plan_chip()
        if not self.writable:
            panel = {**panel, "primary": None}
        return {**panel, "chips": chips}

    def _url(self, name: str, *args: Any) -> str:
        return reverse(f"med_nutrition:{name}", args=(self.organization_id, *(args or (self.chart_id,))))

    def _assess(self) -> dict[str, Any]:
        if self.draft is not None:
            return {"label": gettext("Continuar avaliação"), "url": self._url("assessment_edit", self.draft.sysid)}
        return {
            "label": gettext("Nova avaliação"),
            "url": self._url("assessment_new"),
            "method": "post",
            "icon": "plus",
        }

    def _next(self) -> dict[str, Any]:
        """A draft of one's own comes before a new plan."""
        if self.draft is not None:
            return self._assess()
        return {"label": gettext("Novo plano"), "url": self._url("plan_new"), "icon": "plus"}

    def _evolution(self) -> dict[str, Any]:
        return {"label": gettext("Ver evolução"), "url": self._url("evolution_chart")}

    def _plan_chip(self) -> list[dict[str, str]]:
        if self.plan is None:
            return []
        if self.plan.ends_on is None:
            return [chip("neutral", gettext("Plano vigente %(code)s") % {"code": self.plan.code})]
        soon = (self.plan.ends_on - self.today).days <= PLAN_ENDING_DAYS
        text = gettext("Plano vigente %(code)s, vence em %(day)s") % {
            "code": self.plan.code,
            "day": _day(self.plan.ends_on),
        }
        return [chip("warning" if soon else "neutral", text)]

    def _measured_title(self) -> str:
        last = self.standing[-1]
        weight = comparison.quantity(last.weight_kg, "kg")
        before = self.standing[-2] if len(self.standing) > 1 else None
        delta = comparison.difference(last.weight_kg, before.weight_kg) if before is not None else None
        if last.weight_kg is None:
            return gettext("Última avaliação sem peso")
        if delta is None:
            return weight
        day = _day(timezone.localdate(before.assessed_at))
        if delta == 0:
            return gettext("%(weight)s, igual a %(day)s") % {"weight": weight, "day": day}
        return gettext("%(weight)s, %(change)s que em %(day)s") % {
            "weight": weight,
            "change": comparison.change(delta, "kg"),
            "day": day,
        }

    def _values(self) -> str:
        """ "IMC 23,2 · cintura 84 cm · gordura 21,4% · meta 70 kg, falta 1 kg.", with only what exists."""
        last = self.standing[-1]
        parts = []
        if last.bmi is not None:
            parts.append(gettext("IMC %(value)s") % {"value": comparison.number(last.bmi)})
        if last.waist_cm is not None:
            parts.append(gettext("cintura %(value)s") % {"value": comparison.quantity(last.waist_cm, "cm")})
        if last.fat_percent is not None:
            parts.append(gettext("gordura %(value)s") % {"value": comparison.quantity(last.fat_percent, "%")})
        wanted = self.profile.target_weight_kg if self.profile is not None else None
        if wanted is not None:
            text = gettext("peso desejado %(value)s") % {"value": comparison.quantity(wanted, "kg")}
            missing = comparison.difference(last.weight_kg, wanted)
            if missing:
                text += ", " + gettext("a %(value)s") % {"value": comparison.quantity(abs(missing), "kg")}
            parts.append(text)
        return " · ".join(parts) + "." if parts else ""

    def _measured(self) -> dict[str, Any]:
        moment = timezone.localtime(self.standing[-1].assessed_at)
        when = _day(moment.date())
        if moment.date() == self.today:
            when = gettext("hoje, %(time)s") % {"time": date_format(moment, "TIME_FORMAT")}
        return {
            "eyebrow": gettext("Situação atual · avaliação de %(when)s") % {"when": when},
            "title": self._measured_title(),
            "detail": self._values(),
            "secondary": self._evolution(),
            "primary": self._next(),
        }

    def _unmeasured(self) -> dict[str, Any]:
        return {
            "eyebrow": gettext("Situação atual"),
            "title": gettext("Nenhuma avaliação finalizada"),
            "detail": gettext("O peso, o IMC e a evolução aparecem na primeira avaliação finalizada."),
            "secondary": None,
            "primary": self._assess(),
        }

    def _first_visit(self) -> dict[str, Any]:
        title = gettext("Ainda não há medidas")
        if self.name:
            title = gettext("Ainda não há medidas de %(name)s") % {"name": self.name}
        return {
            "eyebrow": gettext("Primeira consulta"),
            "title": title,
            "detail": gettext("Comece pela avaliação. O recordatório de 24 horas pode ser feito antes ou depois."),
            "secondary": {
                "label": gettext("Fazer recordatório"),
                "url": self._url("survey_new"),
                "method": "post",
                "icon": "plus",
            }
            if self.writable
            else None,
            "primary": self._assess(),
        }

    def _pregnant(self) -> dict[str, Any]:
        weeks = gettext("%(weeks)s semanas") % {"weeks": self.pregnancy.gestational_days // 7}
        last = self.weighings[-1] if self.weighings else None
        detail = gettext("Nenhuma pesagem desde o início da gestação.")
        title = weeks
        if last is not None:
            words = {
                "below": gettext("ganho de peso abaixo da faixa"),
                "within": gettext("ganho de peso dentro da faixa"),
                "above": gettext("ganho de peso acima da faixa"),
            }
            if last.situation:
                title = f"{weeks}, {words[last.situation]}"
            when = {"weight": comparison.quantity(last.weight_kg, "kg"), "day": _day(last.weighed_on)}
            detail = (
                gettext("%(weight)s na avaliação em rascunho de %(day)s") % when
                if last.status == "draft"
                else gettext("%(weight)s em %(day)s") % when
            )
            amount = comparison.quantity(abs(last.gain_kg), "kg")
            detail += " · " + (gettext("perdeu %(amount)s") if last.gain_kg < 0 else gettext("ganhou %(amount)s")) % {
                "amount": amount
            }
            if last.expected_low_kg is not None:
                detail += gettext(", esperado de %(low)s a %(high)s kg") % {
                    "low": comparison.number(last.expected_low_kg),
                    "high": comparison.number(last.expected_high_kg),
                }
            detail += "."
        return {
            "eyebrow": gettext("Situação atual · gestante"),
            "title": title,
            "detail": detail,
            "secondary": {"label": gettext("Ver gestação"), "url": self._url("pregnancy")},
            "primary": self._assess(),
        }

    def _training(self) -> dict[str, Any]:
        parts = []
        if self.standing:
            parts.append(self._values())
        if self.phase.target_kcal:
            parts.append(
                gettext("Meta da fase: %(kcal)s kcal por dia.") % {"kcal": comparison.number(self.phase.target_kcal)}
            )
        if self.next_phase is not None:
            parts.append(
                gettext("A próxima fase, %(name)s, começa em %(day)s.")
                % {"name": self.next_phase.label, "day": _day(self.next_phase.starts_on)}
            )
        return {
            "eyebrow": gettext("Situação atual · fase %(name)s, até %(day)s")
            % {"name": self.phase.label, "day": _day(self.phase.ends_on)},
            "title": self._measured_title() if self.standing else gettext("Nenhuma avaliação finalizada"),
            "detail": " ".join(part for part in parts if part),
            "secondary": {"label": gettext("Ver periodização"), "url": self._url("periodizations")},
            "primary": self._next(),
        }


def phases(periodizations: Any, today: date) -> tuple[Any, Any]:
    """The current phase of an active periodization and the one after it (``None`` without one)."""
    for periodization in periodizations:
        if not periodization.is_active:
            continue
        current = next((phase for phase in periodization.phases if phase.starts_on <= today <= phase.ends_on), None)
        if current is not None:
            later = [phase for phase in periodization.phases if phase.starts_on > today]
            return current, min(later, key=lambda phase: phase.starts_on, default=None)
    return None, None
