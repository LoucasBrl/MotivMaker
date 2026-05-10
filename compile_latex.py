from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path


ROOT = Path(__file__).resolve().parent
RECENT_DIR = ROOT / "recent"
PDF_DIR = ROOT / "pdf"
BUILD_ROOT = ROOT / "build" / "latex_compiler"
IMAGE_DIR = ROOT / "images"


@dataclass(frozen=True)
class FamilySpec:
    name: str
    source_dir: Path
    final_dir: Path
    hash_json: Path
    template_name: str
    kind: str


FAMILIES = (
    FamilySpec(
        name="cv",
        source_dir=ROOT / "tex" / "cv",
        final_dir=PDF_DIR / "cv",
        hash_json=ROOT / "tex" / "cv" / "hash" / "hash.json",
        template_name="template_cv.tex",
        kind="cv",
    ),
    FamilySpec(
        name="entreprises",
        source_dir=ROOT / "tex" / "lettres_entreprises",
        final_dir=PDF_DIR / "lettres_entreprises",
        hash_json=ROOT / "tex" / "lettres_entreprises" / "hash" / "hash.json",
        template_name="template_entreprise.tex",
        kind="enterprise",
    ),
    FamilySpec(
        name="ecoles",
        source_dir=ROOT / "tex" / "lettres_ecoles",
        final_dir=PDF_DIR / "lettres_ecoles",
        hash_json=ROOT / "tex" / "lettres_ecoles" / "hash" / "hash.json",
        template_name="template_etablissement.tex",
        kind="school",
    ),
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def safe_jobname(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._ \-]+", "_", value).strip("._-")
    return cleaned or "latex_output"


def output_basename(spec: FamilySpec, source_stem: str) -> str:
    if spec.kind == "enterprise" and source_stem.startswith("lm_"):
        return f"lettre_{source_stem[3:]}"
    if spec.kind == "school" and source_stem.startswith("lettre_ecole_"):
        return f"lettre_{source_stem[len('lettre_ecole_') :]}"
    return source_stem


def family_sources(spec: FamilySpec) -> list[Path]:
    if not spec.source_dir.exists():
        return []
    return sorted(spec.source_dir.glob("*.tex"))


def read_json_map(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(key): str(value) for key, value in data.items()}


def write_json_map(path: Path, data: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(dict(sorted(data.items())), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def migrate_legacy_hashes(spec: FamilySpec) -> dict[str, str]:
    hashes = read_json_map(spec.hash_json)
    if not spec.source_dir.exists():
        return hashes

    hash_dir = spec.source_dir / "hash"
    if not hash_dir.exists():
        if not spec.hash_json.exists():
            write_json_map(spec.hash_json, hashes)
        return hashes

    for hash_file in sorted(hash_dir.glob("*.hash")):
        content = hash_file.read_bytes().decode("latin-1", errors="ignore")
        match = re.search(r"[0-9a-fA-F]{64}", content)
        if match:
            hashes.setdefault(f"{hash_file.stem}.tex", match.group(0).lower())
        hash_file.unlink()

    write_json_map(spec.hash_json, hashes)
    return hashes


def build_source_index() -> dict[str, FamilySpec]:
    index: dict[str, FamilySpec] = {}
    for spec in FAMILIES:
        for source in family_sources(spec):
            index[output_basename(spec, source.stem)] = spec
    return index


def move_recent_pdfs() -> None:
    if not RECENT_DIR.exists():
        RECENT_DIR.mkdir(parents=True, exist_ok=True)
        return

    target_index = build_source_index()
    for pdf_file in sorted(RECENT_DIR.glob("*.pdf")):
        spec = target_index.get(pdf_file.stem)
        if spec is None:
            print(f"[WARN] PDF ignore dans recent: {pdf_file.name}")
            continue

        spec.final_dir.mkdir(parents=True, exist_ok=True)
        destination = spec.final_dir / pdf_file.name
        if destination.exists():
            destination.unlink()
        shutil.move(str(pdf_file), str(destination))
        print(f"[MOVE] {pdf_file.name} -> {destination.relative_to(ROOT)}")


def remove_generated_files(directory: Path, stem: str) -> None:
    if not directory.exists():
        return

    extensions = (".aux", ".log", ".out", ".toc", ".synctex.gz", ".fls")
    for extension in extensions:
        candidate = directory / f"{stem}{extension}"
        if candidate.exists():
            candidate.unlink()


def copy_template_and_images(spec: FamilySpec, work_dir: Path) -> None:
    work_dir.mkdir(parents=True, exist_ok=True)

    if IMAGE_DIR.exists():
        dest_images = work_dir / "images"
        if dest_images.exists():
            shutil.rmtree(dest_images)
        shutil.copytree(IMAGE_DIR, dest_images)

    template_source = ROOT / "utils" / "templates" / spec.template_name
    if template_source.exists():
        shutil.copy2(template_source, work_dir / spec.template_name)


def prepare_work_dir(spec: FamilySpec) -> Path:
    work_dir = BUILD_ROOT / spec.name
    if work_dir.exists():
        shutil.rmtree(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    copy_template_and_images(spec, work_dir)
    return work_dir


def compile_cv(spec: FamilySpec, source: Path, work_dir: Path) -> tuple[bool, str]:
    source_copy = work_dir / "source.tex"
    shutil.copy2(source, source_copy)

    jobname = safe_jobname(output_basename(spec, source.stem))
    command = [
        "pdflatex",
        "-interaction=nonstopmode",
        "-halt-on-error",
        f"-jobname={jobname}",
        f"-output-directory={RECENT_DIR}",
        source_copy.name,
    ]
    result = subprocess.run(command, cwd=work_dir, capture_output=True, text=True)
    remove_generated_files(work_dir, jobname)
    remove_generated_files(RECENT_DIR, jobname)
    return result.returncode == 0, result.stdout + result.stderr


def compile_letter(spec: FamilySpec, source: Path, work_dir: Path) -> tuple[bool, str]:
    source_copy = work_dir / "source.tex"
    shutil.copy2(source, source_copy)

    wrapper_path = work_dir / "build.tex"
    wrapper_path.write_text(
        "\n".join(
            [
                "\\documentclass[a4paper,12pt]{article}",
                f"\\input{{{spec.template_name}}}",
                "\\begin{document}",
                "\\input{source.tex}",
                "\\end{document}",
                "",
            ]
        ),
        encoding="utf-8",
    )

    jobname = safe_jobname(output_basename(spec, source.stem))
    command = [
        "pdflatex",
        "-interaction=nonstopmode",
        "-halt-on-error",
        f"-jobname={jobname}",
        f"-output-directory={RECENT_DIR}",
        wrapper_path.name,
    ]
    result = subprocess.run(command, cwd=work_dir, capture_output=True, text=True)
    remove_generated_files(work_dir, jobname)
    remove_generated_files(RECENT_DIR, jobname)
    return result.returncode == 0, result.stdout + result.stderr


def compile_family(spec: FamilySpec, hashes: dict[str, str]) -> dict[str, str]:
    print()
    print(f"=== {spec.name.upper()} ===")
    work_dir = prepare_work_dir(spec)
    updated_hashes = dict(hashes)

    for source in family_sources(spec):
        key = source.name
        current_hash = sha256_file(source)
        stored_hash = hashes.get(key)
        
        final_pdf = spec.final_dir / f"{output_basename(spec, source.stem)}.pdf"

        if stored_hash == current_hash and final_pdf.exists():
            print(f"[SKIP] {source.name}")
            continue

        print(f"[BUILD] {source.name}")
        if spec.kind == "cv":
            ok, output = compile_cv(spec, source, work_dir)
        else:
            ok, output = compile_letter(spec, source, work_dir)

        if not ok:
            print(f"[ERROR] Compilation failed for {source.name}")
            print(output.strip())
            continue

        jobname = safe_jobname(output_basename(spec, source.stem))
        built_pdf = RECENT_DIR / f"{jobname}.pdf"
        if not built_pdf.exists():
            print(f"[ERROR] Missing PDF for {source.name}")
            print(output.strip())
            continue

        updated_hashes[key] = current_hash
        print(f"[OK] {built_pdf.name}")

    write_json_map(spec.hash_json, updated_hashes)
    return updated_hashes


def ensure_directories() -> None:
    RECENT_DIR.mkdir(parents=True, exist_ok=True)
    PDF_DIR.mkdir(parents=True, exist_ok=True)
    BUILD_ROOT.mkdir(parents=True, exist_ok=True)
    for spec in FAMILIES:
        spec.final_dir.mkdir(parents=True, exist_ok=True)
        spec.hash_json.parent.mkdir(parents=True, exist_ok=True)
        migrate_legacy_hashes(spec)


def cleanup_artifacts() -> None:
    for directory in (RECENT_DIR, BUILD_ROOT, ROOT):
        if not directory.exists():
            continue
        for extension in (".aux", ".log", ".out", ".toc", ".synctex.gz", ".fls"):
            for candidate in directory.rglob(f"*{extension}"):
                if candidate.is_file():
                    candidate.unlink()


def main() -> int:
    ensure_directories()
    cleanup_artifacts()
    move_recent_pdfs()

    for spec in FAMILIES:
        hashes = read_json_map(spec.hash_json)
        compile_family(spec, hashes)

    cleanup_artifacts()

    print()
    print("Termine. Les nouveaux PDF restent dans recent/ jusqu'au prochain passage.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())