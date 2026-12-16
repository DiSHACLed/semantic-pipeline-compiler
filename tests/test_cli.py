"""The ``semantic-pipeline-compile`` command line and its reusable helpers.

A full compile through the CLI takes as long as the end-to-end tests,
so these tests cover argument handling and ``--list``; the compile
path itself is ``CompilationRunner`` + ``FileMaterializer``, tested
elsewhere.
"""

from pathlib import Path

import pytest

from compilers import DATA_ROOT, PipelineGeneratorConfig
from compilers.cli import build_parser, config_from_arguments, list_pipelines, main

PIPELINES = DATA_ROOT / "pipelines"


def test_data_root_holds_the_shipped_files():
    for path in [*PipelineGeneratorConfig.graph_files, *PipelineGeneratorConfig.inference_files]:
        assert Path(path).is_file(), path


def test_unchanged_arguments_reuse_the_preset():
    args = build_parser().parse_args(["demo:DishacledPipeline", "-o", "out"])
    assert config_from_arguments(PipelineGeneratorConfig, args) is PipelineGeneratorConfig


def test_graph_files_are_appended_and_compilers_kept():
    extra = PIPELINES / "pipeline_definition_fietsstallingen.revised.ttl"
    args = build_parser().parse_args(["fs:PublisherPipeline", "-g", str(extra), "-o", "out"])
    config = config_from_arguments(PipelineGeneratorConfig, args)
    assert config.graph_files == [*PipelineGeneratorConfig.graph_files, extra.resolve()]
    assert config.inference_files == list(PipelineGeneratorConfig.inference_files)
    assert config.compilers == list(PipelineGeneratorConfig.compilers)


def test_no_default_graphs_loads_only_the_given_files():
    extra = PIPELINES / "pipeline_definition.ttl"
    args = build_parser().parse_args(["--no-default-graphs", "-g", str(extra), "--list"])
    config = config_from_arguments(PipelineGeneratorConfig, args)
    assert config.graph_files == [extra.resolve()]


def test_missing_file_is_reported():
    args = build_parser().parse_args(["x:y", "-g", "does-not-exist.ttl", "-o", "out"])
    with pytest.raises(FileNotFoundError):
        config_from_arguments(PipelineGeneratorConfig, args)


def test_list_names_the_demonstrator():
    ids = [pipeline_id for pipeline_id, _ in list_pipelines(PipelineGeneratorConfig)]
    assert "demo:DishacledPipeline" in ids


def test_out_is_required_for_a_compile():
    with pytest.raises(SystemExit) as exc:
        main(["demo:DishacledPipeline"])
    assert exc.value.code == 2


def test_unknown_pipeline_is_a_clean_error(tmp_path, capsys):
    assert main(["demo:DoesNotExist", "-o", str(tmp_path)]) == 2
    assert "demo:DoesNotExist" in capsys.readouterr().err
