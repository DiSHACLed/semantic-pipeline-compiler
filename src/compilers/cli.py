"""Command line interface: ``semantic-pipeline-compile``.

Compiles one pipeline definition with :data:`PipelineGeneratorConfig`
and writes the build to a folder::

    semantic-pipeline-compile demo:DishacledPipeline -o out/dishacled-full
    semantic-pipeline-compile ex:MyPipeline -g my_pipeline.ttl -o out/mine
    semantic-pipeline-compile --list

The command only changes *which files* a preset loads; the compilers
that take part are always the preset's own. The helpers
:func:`add_config_arguments`, :func:`config_from_arguments`,
:func:`list_pipelines` and :func:`summarize_validation` are public so
that other presets (``semantic-pipeline-validate``) offer the same
options.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from rdfine import GraphReader

from .compilation_runner import CompilationConfig, CompilationRunner
from .core.validation_report_compiler import ValidationReportCompiler


# ----------------------------------------------------------------------
# Reusable pieces (also used by semantic-pipeline-validator).
# ----------------------------------------------------------------------


def add_config_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the options that select which files a preset loads."""
    parser.add_argument(
        "pipeline_id",
        nargs="?",
        help="pipeline definition to compile, as a CURIE bound in the "
        "loaded files (e.g. demo:DishacledPipeline) or as a full IRI",
    )
    parser.add_argument(
        "-g",
        "--graph",
        action="append",
        default=[],
        metavar="FILE",
        type=Path,
        help="extra RDF file to load (pipeline definition, catalog "
        "extension, shapes); repeatable",
    )
    parser.add_argument(
        "--no-default-graphs",
        action="store_true",
        help="do not load the shipped catalog and example pipelines; "
        "load only the --graph files",
    )
    parser.add_argument(
        "-r",
        "--rules",
        action="append",
        default=[],
        metavar="FILE",
        type=Path,
        help="extra inference-rule YAML to apply; repeatable",
    )
    parser.add_argument(
        "--no-default-rules",
        action="store_true",
        help="do not apply the shipped inference rules",
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="list the pipeline definitions in the loaded files and exit",
    )


def config_from_arguments(
    preset: CompilationConfig, args: argparse.Namespace
) -> CompilationConfig:
    """The preset, with its file lists adjusted by the command line.

    Returns ``preset`` itself when nothing was changed, so its graph
    cache is reused.
    """
    for path in [*args.graph, *args.rules]:
        if not path.is_file():
            raise FileNotFoundError(f"no such file: {path}")
    if not (args.graph or args.rules or args.no_default_graphs or args.no_default_rules):
        return preset
    graph_files = [] if args.no_default_graphs else list(preset.graph_files)
    inference_files = [] if args.no_default_rules else list(preset.inference_files)
    return CompilationConfig(
        compilers=list(preset.compilers),
        graph_files=[*graph_files, *(p.resolve() for p in args.graph)],
        inference_files=[*inference_files, *(p.resolve() for p in args.rules)],
        public_id=preset.public_id,
    )


def list_pipelines(config: CompilationConfig) -> list[tuple[str, str]]:
    """``(id, label)`` of every ``tcs:PipelineDefinition`` in the loaded graph."""
    reader = GraphReader(config.get_graph())
    rows = reader.select(
        "?pipeline ?label",
        "?pipeline a tcs:PipelineDefinition . OPTIONAL { ?pipeline rdfs:label ?label }",
    )
    pipelines: dict[str, str] = {}
    for _, row in rows.iterrows():
        label = row["label"]
        pipelines.setdefault(str(row["pipeline"]), "" if label is None or label != label else str(label))
    return sorted(pipelines.items())


def summarize_validation(runner: CompilationRunner) -> tuple[bool, str]:
    """Whether the build is valid (spec 4.5), and a one-line summary."""
    report = runner.compilers.get(ValidationReportCompiler)
    if report is None:
        return False, "validation: not run"
    conforms = report.conforms is True
    matches = getattr(report, "throughput_matches", None)
    counts = {"true": 0, "false": 0, "unknown": 0}
    if matches is not None:
        for value in matches["matches"]:
            key = "unknown" if value is None else ("true" if value else "false")
            counts[key] += 1
    valid = conforms and counts["false"] == 0
    summary = (
        f"validation: {'VALID' if valid else 'INVALID'} "
        f"(SHACL conforms: {conforms}; channel matches: "
        f"{counts['true']} true, {counts['false']} false, "
        f"{counts['unknown']} unknown)"
    )
    return valid, summary


def print_pipelines(config: CompilationConfig) -> None:
    for pipeline_id, label in list_pipelines(config):
        print(f"{pipeline_id}\t{label}" if label else pipeline_id)


# ----------------------------------------------------------------------
# semantic-pipeline-compile
# ----------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="semantic-pipeline-compile",
        description="Compile a semantic pipeline definition into a "
        "deployable Docker Compose project.",
    )
    add_config_arguments(parser)
    parser.add_argument(
        "-o",
        "--out",
        type=Path,
        metavar="DIR",
        help="project folder to write the build to (required unless --list)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    from .file_materializer import FileMaterializer
    from .pipeline_generator import PipelineGeneratorConfig

    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.list and (args.pipeline_id is None or args.out is None):
        parser.error("a pipeline id and --out are required (or use --list)")

    try:
        config = config_from_arguments(PipelineGeneratorConfig, args)
        if args.list:
            print_pipelines(config)
            return 0
        runner = CompilationRunner(args.pipeline_id, config)
        build_graph = runner.compile()
        written = FileMaterializer(build_graph).write(args.out)
    except Exception as exc:  # noqa: BLE001 - report any failure as a clean CLI error
        print(f"error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2

    out_dir = args.out.resolve()
    for path in written:
        print(f"  {path.relative_to(out_dir)}")
    print(f"{len(written)} files written to {out_dir}")
    # A failed validation does not stop a build (spec 4.6), so the exit
    # code stays 0; the report is in validation/validation-report.ttl.
    print(summarize_validation(runner)[1])
    return 0


if __name__ == "__main__":
    sys.exit(main())
