# semantic-pipeline-compiler

Reference implementation of the **pipeline generator** conformance class of the [Semantic Pipeline Specification](https://github.com/DiSHACLed/semantic-pipeline-specification). It compiles an RDF pipeline definition into a deployable Docker Compose project. Supported frameworks: **RDF-Connect**, **LDIO**, **Apache NiFi** and **semantic.works**.

> **What lives where.** The specification defines *what* a build is: the vocabulary, how a compilation run works, the framework-independent stages (seeding, enrichment, container assignment, bridging, segmentation, finalization), validation and materialization. This README does not repeat it. It covers what the specification leaves to implementations: the Python API, the framework compilers, the shipped catalog, how to extend the code, and the known limitations.
>
> Standalone validation (without generating files) lives in [semantic-pipeline-validator](https://github.com/DiSHACLed/semantic-pipeline-validator), which reuses this package.

## Table of contents

1. [Installation](#1-installation)
2. [Usage](#2-usage)
3. [Repository layout](#3-repository-layout)
4. [Implementation notes](#4-implementation-notes)
5. [Framework compilers](#5-framework-compilers)
6. [The component catalog](#6-the-component-catalog)
7. [Extending the compiler](#7-extending-the-compiler)
8. [Testing](#8-testing)
9. [Limitations](#9-limitations)
10. [Roadmap](#10-roadmap)

## 1. Installation

Requires **Python 3.11+**.

```bash
pip install "semantic-pipeline-compiler @ git+https://github.com/DiSHACLed/semantic-pipeline-compiler@v0.1.0"
```

This installs [rdfine](https://github.com/DiSHACLed/rdfine) and the other dependencies, the shipped catalog, example pipelines and inference rules, and two commands: `semantic-pipeline-compile` and `rdfc-catalog-harvest`.

For development (editing the code or the catalog), from a clone:

```bash
pip install -e ".[dev]"
```

An editable install reads `data/` straight from the clone, so catalog edits take effect without reinstalling. A regular install ships a copy of `data/` inside the package; `compilers.DATA_ROOT` points at whichever is in use.

The repository holds two packages:

| Package | Role |
| --- | --- |
| `compilers` | The compiler itself. |
| `rdfc_catalog_harvest` | Generates the RDF-Connect part of the catalog ([§6.2](#62-generating-the-rdf-connect-catalog)). |

## 2. Usage

### 2.1. Command line

```bash
semantic-pipeline-compile --list                                        # pipelines in the shipped files
semantic-pipeline-compile demo:DishacledPipeline -o out/dishacled-full
semantic-pipeline-compile ex:MyPipeline -g my_pipeline.ttl -o out/mine  # your own definition + shipped catalog
```

| Option | Meaning |
| --- | --- |
| `PIPELINE_ID` | the `tcs:PipelineDefinition` to compile, as a CURIE bound in the loaded files or a full IRI |
| `-o, --out DIR` | project folder to write the build to; existing files are overwritten |
| `-g, --graph FILE` | extra RDF file to load (pipeline definition, catalog extension, shapes); repeatable |
| `--no-default-graphs` | load only the `--graph` files, not the shipped catalog and example pipelines |
| `-r, --rules FILE` | extra inference-rule YAML; repeatable |
| `--no-default-rules` | do not apply the shipped inference rules |
| `--list` | list the pipeline definitions in the loaded files and exit |

The command prints the files written and a one-line validation summary. A failed validation does not stop the build (spec [4.6](https://github.com/DiSHACLed/semantic-pipeline-specification#46-effect-of-a-failed-validation)): the exit code is `0` unless compilation itself fails (`2`). The full report is in `validation/validation-report.ttl`. To validate without generating, use `semantic-pipeline-validate` from [semantic-pipeline-validator](https://github.com/DiSHACLed/semantic-pipeline-validator), which takes the same options.

The options only change which files the preset loads; the compilers are always those of `PipelineGeneratorConfig`. `python -m compilers` works as well.

### 2.2. Python

```python
from compilers import PipelineGenerator, FileMaterializer

gen = PipelineGenerator("demo:DishacledPipeline")
build_graph = gen.compile()                        # rdflib.Graph, self-describing
FileMaterializer(build_graph).write("./out/dishacled-full")
```

`PipelineGenerator(pipeline_id)` is shorthand for `CompilationRunner(pipeline_id, PipelineGeneratorConfig)`. The preset loads the shipped catalog, every pipeline definition under `data/pipelines/` and both inference-rule files, so only a pipeline id is needed.

**Your own files.** Build a `CompilationConfig` and hand it to `CompilationRunner`:

```python
from pathlib import Path
from compilers import CompilationConfig, CompilationRunner, PipelineGeneratorConfig

config = CompilationConfig(
    graph_files=[*PipelineGeneratorConfig.graph_files, Path("my_pipeline.ttl")],
    inference_files=PipelineGeneratorConfig.inference_files,
    compilers=PipelineGeneratorConfig.compilers,
)
build_graph = CompilationRunner("ex:MyPipeline", config).compile()
```

Pass `graph=` instead of `graph_files=` if you already hold an in-memory graph.

**Inspecting a run.** `runner.compilers` maps each compiler class to the instance that ran, in run order. Every instance keeps its intermediate state, and `added_triples` / `removed_triples` show exactly what it contributed:

```python
from compilers import LdioConfigCompiler, PipelineAssembler

gen.compilers[LdioConfigCompiler].df_steps
gen.compilers[PipelineAssembler].added_triples.df
```

`FileMaterializer(...).files` lists the planned writes as a DataFrame before anything touches the disk.

**Notebooks.** `src/demo.ipynb` (full demonstrator; its validation cell needs semantic-pipeline-validator), `src/demo_nifi.ipynb` (NiFi), `src/demo_fietsstallingen.ipynb` (two plans, publisher and consumer, compiled from one graph), and `semantics-demo/` (the SEMANTiCS 2026 demo).

## 3. Repository layout

```
pyproject.toml        package metadata, dependencies, console scripts
data/                 shipped with the package as compilers/data/
  catalog/            framework catalogs, application-profile shapes,
                      catalog-rdfc-requests.ttl + rdfc_harvest/ snapshot
  pipelines/          example pipeline definitions (incl. NiFi deployment overlay)
  inference_rules/    inference_rules.yaml (framework-neutral)
                      rdfc_inference_rules.yaml (RDF-Connect only)
src/
  compilers/          core/ + one subpackage per framework (ldio, nifi, rdfc, sw),
                      cli.py (semantic-pipeline-compile), paths.py (DATA_ROOT)
  rdfc_catalog_harvest/
tests/                pytest suite; EDGE_CASES.md lists covered/open edge cases
out/                  committed example builds
resources/            RDF-Connect docker scaffolding and local processors
docs/                 design notes (pipeline segments, architecture deck)
```

## 4. Implementation notes

### 4.1. Spec concepts in code

| Specification | Code |
| --- | --- |
| Compiler ([3.2](https://github.com/DiSHACLed/semantic-pipeline-specification#32-compilers)) | subclass of `compilers.compiler_abc.Compiler` |
| Trigger | classmethod `applies_to(graph_reader) -> bool`, default `False` |
| Compiler configuration | `CompilationConfig.compilers`: one flat list, no phases |
| Compilation run ([3.3](https://github.com/DiSHACLed/semantic-pipeline-specification#33-compilation-run)) | `CompilationRunner.compile()` |
| Compiler IRI ([3.7](https://github.com/DiSHACLed/semantic-pipeline-specification#37-provenance)) | `Compiler.compiler_iri()`, default `tcs:<ClassName>` |
| Seeding / enrichment / container assignment | `PipelineSeeder` / `PipelineEnricher` / `PipelineAssembler` |
| Bridging | `BridgeTransportCompiler` |
| Segmentation | `SegmentTagger` |
| *(not in spec)* | `GraphReducer`: after segmentation, narrows the build graph to what is reachable from the build node, plus the subgraph of every `sh:NodeShape` |
| Finalization | `ValidationReportCompiler`, `DockerComposeCompiler` |
| Materialization ([5](https://github.com/DiSHACLed/semantic-pipeline-specification#5-deployment)) | `FileMaterializer` (not a compiler; it is the file-system boundary) |

`PipelineSeeder` keeps the full catalog in the graph; `GraphReducer` trims it only after bridging, so `BridgeTransportCompiler` can still find boundary components that no step uses yet.

### 4.2. Writing a compiler

The specification fixes the contract; the code adds these conventions:

- **One constructor argument.** `__init__(graph)`. Run-scoped parameters travel through the graph (the `tcs:CompilationRequest` node), never through the constructor.
- **Two readers.** `input_reader` is a read-only snapshot of the input graph; `output_reader` is reassigned as the compiler works, and `compile()` returns `self.output_reader.graph`. Use only `GraphReader`'s transformation API (`add`, `remove`, `rename`, `construct`), which returns new instances; never mutate `input_reader.graph` directly.
- **`compile()` is a table of contents.** It is an ordered list of calls to the compiler's own public methods, with no inline logic. Each public method is one traceable step; a `_private` helper belongs to exactly one public method and is never called from `compile()`.
- **Verb names.** Every method name contains a verb: `lookup_`, `fold_in_`, `normalize_`, `validate_`, `gather_`, `fill_`, `list_`, `generate_`, `attach_`, `describe_`, `extract_`, `seed_`, …
- **Inspectable state.** Intermediate results (DataFrames, readers) are instance attributes declared in `__init__`, so they can be examined after a run.
- **Files.** Attach output with `compilers.utils.attach_file(self.output_reader, filename=..., filepath=..., content=...)`. The file IRI slug is `re.sub(r"[^a-zA-Z0-9]+", "_", f"{filepath}_{filename}").strip("_")`.
- **Ordering.** Gate on `<build> dct:creator tcs:<UpstreamCompiler>` to run after another compiler; gate on `<?> tcs:runPhase tcs:FinalizePhase` to see the settled build.

### 4.3. Graph caching

`CompilationConfig.get_graph()` parses and infers the graph once per config instance and caches it, so repeated runs with the same preset skip that work. Compilers never mutate the cached graph. Call `config.rebuild_graph()` after editing catalog or rule files in a long-running notebook kernel. The cache is not safe for parallel compiles (threads, pytest-xdist).

## 5. Framework compilers

The specification only fixes the contract for framework compilers ([3.5](https://github.com/DiSHACLed/semantic-pipeline-specification#35-framework-compilers)). These ship with this implementation:

| Framework | Compiler | Output / effect |
| --- | --- | --- |
| LDIO | `LdioConfigCompiler` | `ldio/pipelines/<segment>.yml` per segment + `ldio/application.yml` (directory-scan startup, "Pattern A2") |
| | `LdioHttpInConfigCompiler` | Entry boundary; serves each segment at `/{segment}` on the orchestrator port (8080); writes `tcs:contentType` for `RdfAdapter` |
| | `LdioHttpOutConfigCompiler` | Exit boundary; `ldio:endpoint`, `ldio:rdf-writer` |
| RDF-Connect | `RdfcConfigCompiler` | `rdfc/pipeline.ttl`; fills `rdfc:reader` / `rdfc:writer` from `tcs:readsFrom` / `tcs:writesTo` |
| | `RdfcDockerFileCompiler` | `rdfc/Dockerfile` (verbatim from the catalog) + `rdfc/pyproject.toml` and `rdfc/package.json` synthesised from the `spdx:Package`s of the components actually used |
| | `RdfcHttpServerConfigCompiler` | Entry boundary; default port 9000, bumped on collision |
| | `RdfcHttpOutConfigCompiler` | Exit boundary |
| NiFi | `NifiConfigCompiler` | `nifi/flow.json`; for local builds with secrets also `nifi-configure` + `nifi/configure_local.py` |
| | `NifiDockerfileCompiler` | `nifi/Dockerfile` (local deployment) |
| | `NifiRemoteCompiler` | remote deployment, see [§5.1](#51-nifi-local-or-remote-deployment) |
| | `NifiListenHttpConfigCompiler` | Entry boundary; default port 9000, bumped on collision |
| | `NifiInvokeHttpConfigCompiler` | Exit boundary |
| semantic.works | `SemanticWorksEnvVarCompiler` | folds step configs into the Compose env vars of the owning service |
| | `VirtuosoCompiler`, `MuClResourcesCompiler`, `MuDispatcherCompiler`, `MuDeltaNotifierCompiler`, `MuAuthorizationCompiler`, `ErrorAlertCompiler` | per-service config files under `semantic-works/config/` |

`BridgeTransportCompiler` only auto-inserts bridges for `default_channel_type = tcs:HttpChannel`. Other transports (e.g. SPARQL Update into semantic.works) must be declared by hand.

### 5.1. NiFi: local or remote deployment

NiFi runs inside the generated Compose stack by default. To deploy the process group into an existing NiFi instance, add to the pipeline definition (or to a separate deployment overlay, see [`data/pipelines/pipeline_definition_nifi.deployment.ttl`](data/pipelines/pipeline_definition_nifi.deployment.ttl)):

```turtle
:DemonstratorPipeline
    nifi:deploymentMode "remote" ;
    nifi:deploymentConfig :NifiRemoteDeployment .

:NifiRemoteDeployment a tcs:PipelineConfig ;
    tcs:embedded [
        nifi:dshUsername [ a tcs:SecretReference ; tcs:secretName "DSH_USERNAME" ] ;
        nifi:dshPassword [ a tcs:SecretReference ; tcs:secretName "DSH_PASSWORD" ] ;
        nifi:dshGatewayUrl "https://gateway.az.kpn-dsh.com/token" ;
        nifi:baseUrl "https://nifi.urban-sense-acc.az.kpn-dsh.com" ;
        nifi:parentProcessGroupId "..."     # optional; root if absent
    ] .
```

**Secrets.** A `tcs:SecretReference` names a host environment variable; its value is never read by the compiler or written to the build graph, flow JSON or Compose file. Compose resolves it at deploy time and mounts it under `/run/secrets/`. The build includes a `.env.example` listing every required variable.

- **Local:** sensitive properties stay out of `flow.json`. A one-shot `nifi-configure` service waits for NiFi, sets them through the local API and restores the authored component state. Run `docker compose up`.
- **Remote:** the local NiFi service is replaced by a one-shot `nifi-deploy` service. Run `docker compose up nifi-deploy`.

## 6. The component catalog

### 6.1. Shipped catalog

| File | Content | Maintained |
| --- | --- | --- |
| `catalog-core.ttl` | framework-neutral terms | by hand |
| `catalog-ldio.ttl` | LDIO components | by hand |
| `catalog-nifi.ttl` | NiFi components | by hand |
| `catalog-sw.ttl` | semantic.works components | by hand |
| `catalog-rdfc.ttl` | RDF-Connect processors | **generated**, do not edit |
| `catalog-rdfc-requests.ttl` | input for the generator | by hand |
| `catalog-rdfc-manual.ttl` | RDF-Connect orchestrator, runners, unpublished components, `:ShaclPathShape` | by hand |
| `catalog-application-profile-shapes.ttl` | model and compiler constraints as targeted shapes | by hand |

### 6.2. Generating the RDF-Connect catalog

An RDF-Connect processor publishes a `processors.ttl` describing itself, so its catalog entry is derived rather than transcribed. The only hand-written input is a request:

```turtle
rdfc:SPARQLIngest a tcs:CatalogRequest ;
    tcs:package "@rdfc/sparql-ingest-processor-ts" ;
    spdx:versionInfo "^2.1.7" .
```

```bash
rdfc-catalog-harvest harvest           # network: resolve versions, refresh data/catalog/rdfc_harvest/
rdfc-catalog-harvest generate          # offline, deterministic: rewrite catalog-rdfc.ttl
rdfc-catalog-harvest generate --check  # non-zero exit if the committed file is stale
```

(`python -m rdfc_catalog_harvest …` is equivalent.) Both commands work on the clone's `data/` folder, so run them from an editable install, or pass `--root` to point them at a checkout.

`harvest` resolves version ranges with real caret/tilde/prerelease semantics, downloads the package, and freezes the Turtle file that declares the component plus a JSON record of registry facts. Both are committed, like a lockfile: a diff in the snapshot means upstream changed, a diff in the request file means policy changed.

| Generated | Derived from |
| --- | --- |
| `rdfs:label`, `rdfs:description` | upstream `rdfs:label` / `rdfs:comment` / `rdfs:description` |
| `dcat:landingPage` | registry repository URL |
| `dct:requires <runner>` | `rdfc:jsImplementationOf` vs `rdfc:pyImplementationOf` |
| `dct:requires [ a spdx:Package ]` | request package; `spdx:suppliedBy` from the language |
| `owl:imports` | package layout + declaring file |
| `dcat:qualifiedRelation` → configShape | the package's own `sh:NodeShape`, translated (below) |

**Shape translation.** Upstream shapes describe the running pipeline; a pipeline definition supplies values as bare IRIs and untyped blank nodes. Five rewrites make them usable as configShapes:

1. `sh:class rdfc:Reader|Writer` → `sh:class tcs:Channel`; the direction is kept on `tcs:upstreamClass`.
2. `sh:class` on a nested config class → `sh:node` to a named shape, targeted with `sh:targetObjectsOf`.
3. `sh:class` on a foreign class → `sh:node` to a hand-written shape if listed in `EXTERNAL_SHAPES` (`rdfc_catalog_harvest/shapes.py`; currently only `rdfl:PathLens` → `:ShaclPathShape`), otherwise demoted to a `tcs:upstreamClass` annotation.
4. `sh:datatype xsd:iri` → `sh:nodeKind sh:IRI`; the original is kept on `tcs:upstreamDatatype` because rdf-lens relies on it at runtime.
5. `sh:minCount` on a channel parameter → `tcs:upstreamMinCount`, since `RdfcConfigCompiler` fills those parameters in.

`:ShaclPathShape` accepts the six path forms rdf-lens implements and rejects `sh:oneOrMorePath`: validation follows what executes, not the full SHACL grammar. The accept/reject matrix is [`tests/test_shacl_path_shape.py`](tests/test_shacl_path_shape.py).

## 7. Extending the compiler

### 7.1. Writing a pipeline definition

See [1.2 Pipeline definitions](https://github.com/DiSHACLed/semantic-pipeline-specification#12-pipeline-definitions) in the specification, and the examples in `data/pipelines/`.

### 7.2. Adding a component to the catalog

- **RDF-Connect processor:** append a `tcs:CatalogRequest` to `catalog-rdfc-requests.ttl` and run `harvest` + `generate`. If auto-detection picks the wrong Turtle file, add `tcs:sourceFile "configs/mine.ttl"`. For unpublished source, vendor it and use `tcs:fromPath` plus `spdx:downloadLocation` (but see [§9.5](#95-dependencies-with-local-sources)). Harvesting fails if the package does not declare the component, which catches upstream renames.
- **Anything else:** write the entry by hand, following [1.3 Component catalog](https://github.com/DiSHACLed/semantic-pipeline-specification#13-component-catalog). Framework compilers additionally need framework-specific properties (e.g. `ldio:type` and `rdfs:label` for LDIO, `owl:imports` for RDF-Connect); these are listed in the shapes the compilers point to. Attach as many shapes as you can, at least a configShape.

### 7.3. Adding a framework

1. Describe the framework's components in a new `catalog-<framework>.ttl`.
2. Add compilers under `src/compilers/<framework>/` following [§4.2](#42-writing-a-compiler) and spec [3.5](https://github.com/DiSHACLed/semantic-pipeline-specification#35-framework-compilers). Typically: one config compiler gated on the framework's orchestrator, plus one per-boundary compiler per Entry/Exit component (it only needs to know where port/endpoint live in that component's config).
3. Export them from `compilers/__init__.py` and add them to `PipelineGeneratorConfig` in [`compilers/pipeline_generator.py`](src/compilers/pipeline_generator.py). A compiler that shapes the build graph (such as a per-boundary compiler) also belongs in `PipelineValidatorConfig` in [semantic-pipeline-validator](https://github.com/DiSHACLed/semantic-pipeline-validator); file-emitting compilers belong to the generator only. Each preset spells out its full configuration on purpose, so this is a change in both repositories (tag a new compiler release and raise the validator's pin).
4. Keep framework-specific things visibly framework-specific: rules in `data/inference_rules/<framework>_inference_rules.yaml`, shapes named `tcs:<Framework>…Shape` with a discriminator in their `sh:target`, harvesting code in `src/<framework>_catalog_harvest/`. A rule or shape that reads one framework's config layout but targets every `tcs:InstancePipelineComponent` will be inherited by the next framework by accident.
5. **Multi-tenancy.** `PipelineAssembler` creates one container per service component and never more. If the framework's runtime can host several pipelines in one container, the config compiler must emit one artifact per segment. If it cannot, add a catalog shape that flags a second step specializing the same component (see [`docs/pipeline-segments-plan.md`](docs/pipeline-segments-plan.md)).
6. Add a pipeline definition using the new framework and test against it.

## 8. Testing

```bash
pip install -e ".[dev]"
pytest
```

The tests need no network: catalog generation runs off the committed snapshot. The end-to-end tests compile the demonstrator several times, so a full run takes a while. [`tests/EDGE_CASES.md`](tests/EDGE_CASES.md) tracks which edge cases are covered by a shape, a compiler guard or a test.

## 9. Limitations

### 9.1. Catalog defaults cannot be overridden per pipeline

`tcs:DefaultConfig` bodies are emitted verbatim. Several semantic.works defaults in `catalog-sw.ttl` actually contain demonstrator content (the `oslc:Error → error-alert` rule in `rules.js`, the alert e-mail template, graph IRIs in the error-alert config, the single public-graph ACL, the minimal dispatcher routes), so every pipeline reusing those components inherits them silently.

### 9.2. Only HTTP bridges are automatic

SPARQL Update bridges (`rdfc:SPARQLIngest` → `sw:mu-identifier`) are typed with `tcs:SparqlUpdateChannel` but must be declared by hand. semantic.works delta-notifier subscriptions are not channels at all and are out of scope.

### 9.3. RDF-Connect topology can be stated twice

A step may wire channels in its config (`rdfc:output …`) and in `tcs:readsFrom` / `tcs:writesTo`. `rdfc_inference_rules.yaml` derives `tcs:derivedReadsFrom` / `tcs:derivedWritesTo` from the config and `tcs:RdfcStepChannelWiringShape` requires every derived edge to be declared. **Load both inference files**, or the check silently passes. Only steps with several outputs (e.g. `rdfc:Sdsify`) still need channels in their config. Note that `tcs:upstreamClass` is overloaded (direction on channel properties, foreign class on `tm:path`), so the rules also require `sh:class tcs:Channel`.

### 9.4. Outdated LDIO service

The LDIO catalog entry uses `ldes/ldi-orchestrator:2.8.0-SNAPSHOT` without volume mounts; generated projects need `2.13.0` and the workbench bind mounts patched in by hand.

### 9.5. Dependencies with local sources

A `file://` `spdx:downloadLocation` is not supported: `RdfcDockerFileCompiler` emits it as an unpinned registry dependency (which fails at install time) and nothing copies the source into the project. The demonstrator's `proc:JsonLdToNQuads` has to be patched by hand.

### 9.6. Catalog generation covers RDF-Connect only

LDIO and semantic.works publish no machine-readable component descriptions. Within RDF-Connect: generated `owl:imports` paths are not checked against the built image, the preserved channel direction is not used yet, and foreign classes not in `EXTERNAL_SHAPES` are documented but not enforced; grep generated output for `tcs:upstreamClass` without `sh:node` when adding components.

### 9.7. Shape matching is a stub

`ValidationReportCompiler.match_shapes` does not yet call [shacl-containment](https://github.com/DiSHACLed/shacl-containment), so every channel is reported as `tcs:matches "unknown"`.

## 10. Roadmap

- [ ] Per-pipeline override of `tcs:DefaultConfig` bodies; move demonstrator content out of `catalog-sw.ttl` ([§9.1](#91-catalog-defaults-cannot-be-overridden-per-pipeline)).
- [ ] Shape matching through shacl-containment ([§9.7](#97-shape-matching-is-a-stub)).
- [ ] Automatic SPARQL Update bridges.
- [ ] Local-source dependencies ([§9.5](#95-dependencies-with-local-sources)).
- [ ] Catalog generation beyond RDF-Connect (needs scrapers for LDIO docs / semantic.works READMEs).
- [ ] Deterministic service order in `docker-compose.yml` (currently graph-iteration order; harmless to Docker, noisy in diffs).
- [ ] Version mapper from the published `tcs:` model to the internal model.
- [ ] Live production verification of the NiFi compilers.
