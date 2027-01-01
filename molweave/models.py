"""Browser payloads use strict types. Never accept an executable, command, plan, or path."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    @field_validator("*", mode="before")
    @classmethod
    def valid_text(cls, v):
        if isinstance(v, str):
            if "\x00" in v:
                raise ValueError("文本含空字符")
            v.encode("utf-8", errors="strict")
        return v


class Molecule(Payload):
    name: str = Field(min_length=1, max_length=128)
    role: Literal[
        "primary",
        "complex",
        "fragment",
        "reactant",
        "product",
        "ts",
        "reference",
        "surface",
        "adsorbate",
        "bulk",
        "polymer",
        "macromolecule",
    ] = "primary"
    format: Literal["description", "xyz", "smiles", "pdb", "cif", "poscar"] = "description"
    text: str = Field(default="", max_length=4_000_000)
    charge: int | None = Field(default=None, ge=-999, le=999)
    multiplicity: int | None = Field(default=None, ge=1, le=999)
    fragments: list[list[int]] = Field(default_factory=list, max_length=128)

    @model_validator(mode="after")
    def structure_input(self):
        self.name = self.name.strip()
        if not self.name:
            raise ValueError("需填写体系名称")
        if not self.text.strip():
            if self.format != "description":
                raise ValueError("结构文本为空，请补齐或改为文字描述")
            self.text = self.name
        if self.format == "smiles" and len(self.text) > 4096:
            raise ValueError("SMILES 太长，可改用结构文件")
        seen = set()
        for group in self.fragments:
            if not group:
                raise ValueError("分片不能为空")
            for n in group:
                if n <= 0 or n > 100000 or n in seen:
                    raise ValueError("片段原子序号从 1 起且不能重复")
                seen.add(n)
        return self


class NewProject(Payload):
    name: str = Field(min_length=1, max_length=128)
    direction: str = Field(min_length=1, max_length=1200)
    solvent: str = Field(default="", max_length=100)
    systems: list[Molecule] = Field(default_factory=list, max_length=8)

    @model_validator(mode="after")
    def project_text(self):
        self.name, self.direction, self.solvent = (
            self.name.strip(),
            self.direction.strip(),
            self.solvent.strip(),
        )
        if not self.name or not self.direction:
            raise ValueError("请填写体系和研究方向")
        if not self.systems:
            self.systems.append(Molecule(name=self.name, text=self.name))
        return self


class PlanChoice(Payload):
    plan_id: str = Field(min_length=1, max_length=128)


class Selection(PlanChoice):
    preview_id: str | None = Field(default=None, min_length=1, max_length=128)
    confirmed: bool = False


SearchTerm = Annotated[str, Field(min_length=1, max_length=96)]
SearchTerms = Annotated[list[SearchTerm], Field(min_length=1, max_length=12)]
TopicSource = Literal[
    "crossref", "europe_pmc", "openalex", "cnjournals", "cn_crossref", "doaj", "cn_doaj"
]


class SearchReturns(PlanChoice):
    updated_at: str = Field(min_length=1, max_length=64)
    return_ids: list[Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]] = Field(
        min_length=1, max_length=2
    )

    @field_validator("return_ids")
    @classmethod
    def different(cls, value):
        if len(value) != len(set(value)):
            raise ValueError("请选择两次不同的主题查询")
        return value


class RestoreSearch(PlanChoice):
    updated_at: str = Field(min_length=1, max_length=64)
    index: int = Field(ge=0)
    source: TopicSource


class SearchOptions(Payload):
    terms: SearchTerms | None = None
    sources: list[TopicSource] | None = Field(default=None, min_length=1, max_length=7)
    date_from: str | None = Field(default=None, max_length=10)
    date_to: str | None = Field(default=None, max_length=10)
    include_partial_dates: bool = False
    limit: int = Field(default=15, ge=1, le=50)
    page: int = Field(default=1, ge=1, le=10)

    journal_issn: str | None = Field(default=None, min_length=8, max_length=9)
    openalex_journals_only: bool = False
    wait_seconds: int = 10

    @field_validator("wait_seconds")
    @classmethod
    def wait(cls, seconds):
        if seconds not in (10, 30):
            raise ValueError("本机等待仅支持 10 或 30 秒")
        return seconds

    def options(self):
        return self.model_dump(include=set(SearchOptions.model_fields), exclude_none=True)


class OpenAlexChoice(Payload):
    use_openalex_key: bool = False


class SearchConfirmation(Payload):
    """Only the confirmation body may carry a credential. Never dump it into project data."""

    model_config = ConfigDict(hide_input_in_errors=True)
    consent: bool
    openalex_api_key: SecretStr | None = Field(default=None, exclude=True, repr=False, max_length=256)


class SearchPreview(SearchOptions, PlanChoice, OpenAlexChoice):
    # Optional for clients predating the per-plan editor. Never part of outgoing parameters.
    updated_at: str | None = Field(default=None, min_length=1, max_length=64)


class Lookup(SearchOptions, OpenAlexChoice, SearchConfirmation):
    online: bool
    plan_id: str | None = Field(default=None, max_length=128)
    preview_id: str | None = Field(default=None, max_length=128)


class DoiPreview(PlanChoice, OpenAlexChoice):
    dois: list[Annotated[str, Field(min_length=1, max_length=320)]] = Field(min_length=1, max_length=8)
    source: Literal["crossref", "openalex", "europe_pmc"] = "crossref"


class DoiLookup(DoiPreview, SearchConfirmation):
    preview_id: str = Field(min_length=1, max_length=128)


class ImportPreview(PlanChoice):
    text: str = Field(min_length=1, max_length=2_000_000)
    source: Literal["auto", "cnki", "wanfang", "vip", "import"] = "auto"
    format: Literal[
        "auto", "ris", "endnote", "noteexpress", "refworks", "bibtex", "csl-json", "gb-journal", "wos"
    ] = "auto"
    review_items: bool = False
    selected_indices: list[Annotated[int, Field(ge=1, le=500)]] | None = Field(
        default=None, min_length=1, max_length=500
    )

    @model_validator(mode="after")
    def import_selection(self):
        if "selected_indices" in self.model_fields_set:
            indices = self.selected_indices
            if not self.review_items or not indices or len(set(indices)) != len(indices):
                raise ValueError("请逐条预览并核对所选条号")
        return self


class ImportBibliography(ImportPreview):
    preview_id: str | None = Field(default=None, min_length=1, max_length=128)
    consent: bool = False


BIBLIOGRAPHY_LIMIT = 5000


class BibliographyChoice(PlanChoice):
    ids: list[Annotated[str, Field(min_length=1, max_length=128)]] = Field(
        max_length=BIBLIOGRAPHY_LIMIT
    )
    updated_at: str | None = Field(default=None, min_length=1, max_length=64)

    @field_validator("ids")
    @classmethod
    def unique(cls, items):
        if len(set(items)) != len(items):
            raise ValueError("请移除重复书目")
        return items


class AssistantPreview(PlanChoice):
    include_system: bool = False
    run_id: str | None = Field(default=None, pattern="^[0-9a-f]{12}$")


class Advice(AssistantPreview):
    preview_id: str = Field(min_length=1, max_length=128)
    consent: bool
    api_key: SecretStr | None = Field(default=None, exclude=True, repr=False, max_length=4096)


class ImportLog(Payload):
    engine: Literal["gaussian", "cp2k"] = "gaussian"
    comparison: bool = False
    system_id: str = Field(pattern="^s[1-8]$")
    text: str = Field(min_length=1, max_length=10 * 1024**2)


class ImportCube(Payload):
    system_id: str = Field(pattern="^s[1-8]$")
    quantity: Literal["orbital", "density"]
    text: str = Field(min_length=1, max_length=16 * 1024**2)
    slice_index: int | None = Field(default=None, ge=1, le=2_000_000)


class Measurement(Payload):
    atoms: list[Annotated[int, Field(ge=1, le=20_000)]] = Field(min_length=2, max_length=4)

    @field_validator("atoms")
    @classmethod
    def distinct_atoms(cls, atoms):
        if len(set(atoms)) != len(atoms):
            raise ValueError("同一测量中的原子编号不能重复")
        return atoms


class Trajectory(Payload):
    system_id: str = Field(pattern="^s[1-8]$")
    text: str = Field(min_length=1, max_length=16 * 1024**2)
    plan_id: str | None = Field(default=None, min_length=1, max_length=128)
    measurements: list[Measurement] = Field(default_factory=list, max_length=6)

    @field_validator("measurements")
    @classmethod
    def unique_measurements(cls, items):
        seen = set()
        for item in items:
            key = tuple(item.atoms)
            if key in seen or key[::-1] in seen:
                raise ValueError("测量项重复，整组倒序也表示同一几何量")
            seen.add(key)
        return items


class StartJob(Payload):
    engine: Literal["gaussian", "pyscf", "vmd", "cp2k", "rdkit", "pymol", "xtb"]
    plan_id: str | None = Field(default=None, max_length=128)
    consent: bool


class LithiumRun(PlanChoice):
    preview_id: str = Field(min_length=1, max_length=128)
    consent: bool


class LithiumCPRun(LithiumRun):
    confirm_fragments: bool


class AlpbPreview(PlanChoice):
    solvent: str = Field(min_length=1, max_length=24, pattern="^[a-z]+$")


class AlpbRun(AlpbPreview):
    preview_id: str = Field(min_length=1, max_length=128)
    consent: bool


class DistanceScan(Payload):
    anchor_a: int = Field(ge=1, le=256)
    anchor_b: int = Field(ge=1, le=256)
    start_angstrom: float = Field(ge=1, le=20, allow_inf_nan=False)
    stop_angstrom: float = Field(ge=1, le=20, allow_inf_nan=False)
    count: int = Field(ge=3, le=8)

    @model_validator(mode="after")
    def bounds(self):
        if self.anchor_a == self.anchor_b:
            raise ValueError("两个锚原子必须分属不同片段")
        if self.stop_angstrom - self.start_angstrom < (self.count - 1) * (0.01 - 1e-12):
            raise ValueError("距离须从小到大，间隔至少 0.01 Å")
        return self


class BatchPreview(PlanChoice):
    source: Literal["xyz", "rdkit", "distance", "trajectory"]
    scan: DistanceScan | None = None
    source_run_id: str | None = Field(default=None, pattern="^[0-9a-f]{12}$")
    text: str | None = Field(default=None, min_length=1, max_length=1_000_000)
    indices: list[Annotated[int, Field(ge=1, le=2000)]] | None = Field(
        default=None, min_length=2, max_length=8
    )

    @model_validator(mode="after")
    def input_source(self):
        if self.source == "trajectory":
            if (
                not self.source_run_id
                or not self.indices
                or self.model_fields_set.intersection({"text", "scan"})
                or len(set(self.indices)) != len(self.indices)
            ):
                raise ValueError("只接受本项目的一条轨迹和 2–8 个互异的原始帧号")
            return self
        if self.source == "distance":
            if self.scan is None or self.model_fields_set.intersection(
                {"text", "source_run_id", "indices"}
            ):
                raise ValueError("距离序列只接受保存的两片段和本次采样参数，不能另传帧或来源")
            return self
        if "scan" in self.model_fields_set:
            raise ValueError("只有两片段距离序列可指定采样参数")
        if self.source == "xyz":
            if not self.text or self.source_run_id is not None or self.indices is not None:
                raise ValueError("上传多帧 XYZ 时请只提供文本")
        elif not self.source_run_id or self.text is not None:
            raise ValueError("复算构象时请选择本项目中的 RDKit 记录，不能另传文本")
        if self.indices is not None and (
            max(self.indices) > 512 or len(set(self.indices)) != len(self.indices)
        ):
            raise ValueError("代表构象的序号不能重复或超出范围")
        return self


class BatchRun(BatchPreview):
    preview_id: str = Field(min_length=1, max_length=128)
    consent: bool


class RelaxPreview(PlanChoice):
    source: Literal["structure", "batch", "relaxed"]
    source_run_id: str | None = Field(default=None, pattern="^[0-9a-f]{12}$")
    frame_index: int | None = Field(default=None, ge=1, le=8)
    precision: Literal["standard", "tight"] = "standard"
    max_steps: int = Field(
        default_factory=lambda data: 200 if data.get("precision") == "tight" else 80, ge=1, le=240
    )

    @model_validator(mode="after")
    def origin(self):
        if self.precision == "standard" and self.max_steps > 120:
            raise ValueError("标准松弛步数上限为 120")
        if self.source == "structure":
            if self.source_run_id is not None or self.frame_index is not None:
                raise ValueError("起始结构不能同时指定批次或帧号")
        elif self.source == "relaxed":
            if self.precision != "tight" or self.source_run_id is None or self.frame_index is not None:
                raise ValueError("续算须选择一条成功的标准松弛记录并使用精细档，不可另传帧号")
        elif self.source_run_id is None or self.frame_index is None:
            raise ValueError("请指定本项目已完成的批次和帧号")
        return self


class RelaxRun(RelaxPreview):
    preview_id: str = Field(min_length=1, max_length=128)
    consent: bool


class RelaxStructure(PlanChoice):
    run_id: str = Field(pattern="^[0-9a-f]{12}$")


class FrequencyPreview(PlanChoice):
    source_run_id: str = Field(pattern="^[0-9a-f]{12}$")


class FrequencyRun(FrequencyPreview):
    preview_id: str = Field(min_length=1, max_length=128)
    consent: bool


class FrequencyMode(RelaxStructure):
    mode_index: int = Field(ge=1, le=91)


class ModeDisplacement(FrequencyMode):
    sign: int = Field(ge=-1, le=1)

    @model_validator(mode="after")
    def direction(self):
        if not self.sign:
            raise ValueError("请指定振型正向或负向")
        return self


class ModeDraft(ModeDisplacement):
    preview_id: str = Field(min_length=1, max_length=128)
    confirmed: bool


Scheme = Literal["jcr", "cas"]
RANKS = {"jcr": ["Q1", "Q2"], "cas": ["1", "2"]}


class ImportTable(Payload):
    scheme: Scheme
    trusted: bool
    text: str = Field(max_length=12_000_000)


class ReviewKey(PlanChoice):
    reference_id: str = Field(min_length=1, max_length=128)


class DoiRevoke(PlanChoice):
    preview_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{32}$")


class ComparisonRevoke(PlanChoice):
    preview_id: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9_-]{32}$")
    comparison_id: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9_-]{32}$")

    @model_validator(mode="after")
    def one(self):
        if (self.preview_id is None) == (self.comparison_id is None):
            raise ValueError("请只指定一份对照或预览。")
        return self


class ComparePreview(ReviewKey, OpenAlexChoice):
    secondary_source: Literal["openalex", "europe_pmc"] = "openalex"


class CompareSources(ComparePreview, SearchConfirmation):
    preview_id: str = Field(min_length=1, max_length=128)


class CitationFields(Payload):
    """Only bibliographic metadata. The server derives origin and verification flags."""

    title: str = Field(min_length=1, max_length=2000)
    authors: list[Annotated[str, Field(min_length=1, max_length=260)]] = Field(
        min_length=1, max_length=200
    )
    journal: str = Field(min_length=1, max_length=600)
    date: str = Field(min_length=4, max_length=10)
    doi: str = Field(default="", max_length=320)
    volume: str = Field(default="", max_length=96)
    issue: str = Field(default="", max_length=96)
    pages: str = Field(default="", max_length=128)
    article_number: str = Field(default="", max_length=128)
    issn: str = Field(default="", max_length=16)
    document_type: str = Field(default="journal-article", max_length=32)
    language: str = Field(default="unknown", max_length=32)
    keywords: list[Annotated[str, Field(max_length=240)]] = Field(default_factory=list, max_length=100)
    classifications: list[Annotated[str, Field(max_length=240)]] = Field(
        default_factory=list, max_length=100
    )


class CurationPreview(PlanChoice):
    fields: CitationFields
    basis: str = Field(min_length=1, max_length=1000)
    reference_id: str | None = Field(default=None, min_length=1, max_length=128)
    comparison_id: str | None = Field(default=None, min_length=1, max_length=128)
    snapshot_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    source_index: int | None = Field(default=None, ge=1, le=32)

    @model_validator(mode="after")
    def stored_source(self):
        if self.snapshot_id is None and self.source_index is None:
            return self
        if not self.snapshot_id or not self.source_index or not self.reference_id or self.comparison_id:
            raise ValueError("请在同一条原题录中选择一个已存版本，不可混用在线对照。")
        if self.fields.model_fields_set != CitationFields.model_fields.keys():
            raise ValueError("请完整提交所选版本的题录，包括需要清空的字段。")
        return self


class CurationSave(CurationPreview):
    preview_id: str = Field(min_length=1, max_length=128)
    confirmed: bool


class CurationRemove(ReviewKey):
    confirmed: bool


class ReuseList(PlanChoice):
    source_project_id: str = Field(pattern="^[0-9a-f]{32}$")


class ReusePreview(ReuseList):
    ids: list[Annotated[str, Field(pattern="^bib-[0-9a-f]{20}$")]] = Field(min_length=1, max_length=50)


class ReuseSave(ReusePreview):
    preview_id: str = Field(min_length=1, max_length=128)
    confirmed: bool


class ArticleReview(ReviewKey):
    li_gas_single_point: bool = False
    li_counterpoise: bool = False
    doi: str = Field(min_length=1, max_length=256)
    source_url: str = Field(min_length=1, max_length=2048)
    method: str = Field(min_length=1, max_length=500)
    basis: str = Field(min_length=1, max_length=500)
    locator: str = Field(min_length=1, max_length=500)
    relevance: str = Field(min_length=1, max_length=2000)
    confirmed: bool


class References(Payload):
    ids: list[str] = Field(max_length=300)
    scheme: Scheme = "jcr"
    ranks: list[str] = Field(default_factory=lambda: ["Q1", "Q2"], min_length=1, max_length=2)

    @model_validator(mode="after")
    def validate_filter(self):
        if len(set(self.ids)) != len(self.ids) or len(set(self.ranks)) != len(self.ranks):
            raise ValueError("请移除重复选择")
        if set(self.ranks) - set(RANKS[self.scheme]):
            raise ValueError("分区条件与体系不符")
        return self
