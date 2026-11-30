from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import yaml
from pydantic import ValidationError

from civicpulse.logging_config import get_logger
from civicpulse.schemas.skill import ComplaintSkill

logger = get_logger("civicpulse.skills.loader")


@dataclass(frozen=True)
class SkillLoadError:
    path: Path
    reason: str


class SkillLoader:
    """Loads, validates, and indexes YAML-based department complaint skills."""

    def __init__(
        self,
        skills_dir: Path,
        email_overrides: dict[str, str] | None = None,
    ) -> None:
        self.skills_dir = Path(skills_dir)
        self.email_overrides = {k.lower(): v for k, v in (email_overrides or {}).items()}
        self._skills: dict[str, ComplaintSkill] = {}
        self._by_dept: dict[str, list[ComplaintSkill]] = {}
        self._load_errors: list[SkillLoadError] = []
        self.reload()

    @property
    def load_errors(self) -> list[SkillLoadError]:
        return list(self._load_errors)

    def reload(self) -> None:
        self._skills.clear()
        self._by_dept.clear()
        self._load_errors.clear()

        if not self.skills_dir.exists() or not self.skills_dir.is_dir():
            reason = f"Skills directory does not exist: {self.skills_dir}"
            logger.warning(reason, extra={"structured": {"skills_dir": str(self.skills_dir)}})
            self._load_errors.append(SkillLoadError(path=self.skills_dir, reason=reason))
            return

        yaml_files = sorted(
            [*self.skills_dir.rglob("*.yaml"), *self.skills_dir.rglob("*.yml")]
        )
        for file_path in yaml_files:
            skill = self._load_single_file(file_path)
            if skill is None:
                continue
            if skill.skill_id in self._skills:
                reason = f"Duplicate skill_id '{skill.skill_id}'"
                logger.warning(reason, extra={"structured": {"path": str(file_path)}})
                self._load_errors.append(SkillLoadError(path=file_path, reason=reason))
                continue
            self._skills[skill.skill_id] = skill
            self._by_dept.setdefault(skill.department_key, []).append(skill)

        logger.info(
            "Loaded complaint skills",
            extra={
                "structured": {
                    "skills_count": len(self._skills),
                    "departments_count": len(self._by_dept),
                    "errors_count": len(self._load_errors),
                }
            },
        )

    def _load_single_file(self, file_path: Path) -> ComplaintSkill | None:
        try:
            raw_text = file_path.read_text(encoding="utf-8")
            parsed = yaml.safe_load(raw_text)
        except (OSError, yaml.YAMLError) as exc:
            reason = f"Failed to parse YAML: {exc}"
            logger.warning(reason, extra={"structured": {"path": str(file_path)}})
            self._load_errors.append(SkillLoadError(path=file_path, reason=reason))
            return None

        if not isinstance(parsed, dict):
            reason = "YAML root must be a mapping"
            logger.warning(reason, extra={"structured": {"path": str(file_path)}})
            self._load_errors.append(SkillLoadError(path=file_path, reason=reason))
            return None

        try:
            skill = ComplaintSkill.model_validate(parsed)
        except ValidationError as exc:
            reason = f"Skill schema validation failed: {exc}"
            logger.warning(reason, extra={"structured": {"path": str(file_path)}})
            self._load_errors.append(SkillLoadError(path=file_path, reason=reason))
            return None

        override = self.email_overrides.get(skill.department_key.lower())
        if override:
            skill = skill.model_copy(
                update={
                    "routing": skill.routing.model_copy(update={"default_email": override})
                }
            )
        return skill

    def get_skill(self, skill_id: str) -> ComplaintSkill | None:
        return self._skills.get(skill_id)

    def list_skills(self) -> list[ComplaintSkill]:
        return list(self._skills.values())

    def list_departments(self) -> dict[str, list[ComplaintSkill]]:
        return {dept: list(skills) for dept, skills in self._by_dept.items()}

    def find_by_department_and_category(
        self,
        department: str | None,
        category: str | None,
    ) -> ComplaintSkill | None:
        norm_dept = (department or "").strip().lower()
        norm_cat = (category or "").strip().lower()
        for skill in self._skills.values():
            cat_match = norm_cat and (
                skill.category.lower() == norm_cat
                or skill.skill_id.lower() == norm_cat
                or skill.skill_id.split("/")[-1].lower() == norm_cat
            )
            dept_match = not norm_dept or (
                skill.department_key.lower() == norm_dept
                or skill.department_name.lower() == norm_dept
            )
            if cat_match and dept_match:
                return skill
        return None

    def match_by_keywords(self, text: str) -> ComplaintSkill | None:
        """Lightweight deterministic fallback matcher using skill keywords."""
        lowered = text.lower()
        best_skill: ComplaintSkill | None = None
        best_score = 0
        for skill in self._skills.values():
            score = 0
            for kw in skill.keywords:
                if kw.lower() in lowered:
                    score += 2 if " " in kw else 1
            if skill.category.lower() in lowered:
                score += 3
            if score > best_score:
                best_score = score
                best_skill = skill
        return best_skill if best_score > 0 else None

    def catalog_summary(self) -> str:
        """Compact catalog of supported departments & skills for dynamic LLM routing."""
        lines: list[str] = []
        for dept_key, skills in sorted(self._by_dept.items()):
            dept_name = skills[0].department_name
            lines.append(f"- Department: {dept_name} (key: {dept_key})")
            for skill in skills:
                lines.append(
                    f"  * skill_id={skill.skill_id} | category={skill.category}: {skill.description}"
                )
        return "\n".join(lines)

    def get_department_routing_records(self) -> Iterable[dict[str, str | bool]]:
        seen: set[str] = set()
        for dept_key, skills in sorted(self._by_dept.items()):
            if dept_key in seen or not skills:
                continue
            seen.add(dept_key)
            routing = skills[0].routing
            yield {
                "department_name": routing.department_name,
                "department_email": routing.default_email,
                "jurisdiction": routing.jurisdiction,
                "active": True,
            }
