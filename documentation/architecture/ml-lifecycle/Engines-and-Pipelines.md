---
id: engines-and-pipelines
status: observed
sources:
  - esml-v2/azure_esml/base_layer/contracts.py
  - esml-v2/azure_esml/domain_layer/pipeline.py
  - esml-v2/azure_esml/domain_layer/runtime.py
  - esml-v2/azure_esml/domain_layer/rollout.py
  - usecase_code/50-ml-model-factory/accelerator/src/ml_model_factory/training.py
  - usecase_code/50-ml-model-factory/accelerator/src/ml_model_factory/serving.py
  - usecase_code/50-ml-model-factory/accelerator/src/ml_model_factory/streaming.py
  - usecase_code/50-ml-model-factory/accelerator/src/ml_model_factory/facade.py
  - usecase_code/50-ml-model-factory/accelerator/src/ml_model_factory/examples.py
  - esmlfac/adapter.py
tests:
  - esml-v2/tests/test_esml_pipeline.py
  - esml-v2/tests/test_esml_runtime.py
  - esml-v2/tests/test_azureml_rollout.py
  - usecase_code/50-ml-model-factory/accelerator/tests/test_lifecycle_e2e.py
  - usecase_code/50-ml-model-factory/accelerator/tests/test_orchestration_matrix.py
  - usecase_code/50-ml-model-factory/accelerator/tests/test_facade.py
  - usecase_code/50-ml-model-factory/accelerator/tests/test_usecases.py
  - esml-v2/tests/test_usecase_facade.py
graph_symbols:
  - esml-v2/azure_esml/domain_layer/pipeline.py::class:ESMLPipelineFactory
  - esml-v2/azure_esml/domain_layer/runtime.py::class:FactoryModelSteps
  - usecase_code/50-ml-model-factory/accelerator/src/ml_model_factory/facade.py::class:UseCaseRunner
reviewed_source: '0fc72a0 + working tree; observed 2026-12-03'
---
# Engines and pipelines

## Observed architecture

`azure_esml` separates app composition, ESML domain contracts and generic base-layer backends. `ESMLPipelineFactory` builds an offline `PipelinePlan`; SDK v2 and CLI v2 consume the same rendered pipeline. The new API is not an import-compatible shim for retained `esml`, `esmlfac` and `esmlrt` implementations.

Current pipeline types cover input-to-gold refinement, refinement plus inference, explicitly mapped Databricks inference, prepared-gold inference, native AutoML training and manual training. Runtime steps preserve raw bronze, validate silver, produce distinct gold, split and train/evaluate. Learned preprocessing belongs in training-only pipelines, avoiding fitting transforms on the holdout.

Canonical `ml_model_factory` engines supply training, evaluation, selection, batch/online/streaming inference and lake orchestration. Thin user-facing notebooks/configuration select these engines; the example matrix is not evidence that every task, dataset, environment or backend is deployed and certified.

The ESML wheel build includes the same canonical model-factory code. It does not introduce another implementation or require a sibling editable checkout in installed consumers.

`UseCaseRunner` (`ml_model_factory.facade`, exported as `azure_esml.UseCaseRunner`) is the facade behind every generated leaf notebook. It binds one scenario to one catalog leaf and maps each lifecycle step to one existing factory CLI command, shared submission script or `AzureMLRollout` call (`uc.esml`). It adds no training, scoring or deployment logic and keeps the notebooks' guards (one submission route, immutable model IDs, new component versions, receipts). `dry_run=True` records commands without running them. Notebooks import it from the checkout's `accelerator/src`, so consumer copies without an `esml-v2` checkout still run; ESML steps locate `azure_esml` lazily.

## Execution gates

Rendering, source/data registration, training submission, successful job completion, model registration, endpoint publication and invocation are distinct operations. `AzureMLRollout` retains actual job/registration/inference receipts and applies scope, lineage and quality checks. Training records a submission intent before submitting. After an interruption it resumes the recorded job instead of resubmitting, and an uncertain submission must be reconciled before anything else happens. When model selection keeps the champion, inference may explicitly target that retained champion. `GOLD_INFERENCE` applies the model signature's numeric and datetime types before predicting, as local and online scoring do. Integer-valued requests therefore score models whose signatures declare doubles. Explicit cloud execution flags in model-factory examples do not replace human authorization or required cloud permissions.

Built-in scenarios keep their fixed model numbers 1-11. A consumer scenario outside that catalog needs a reviewed `model_numbers` entry from 12 to 999 in the rollout configuration, together with its own scenario file. Generated notebooks resolve both kinds through `uc.esml.prepare`, which calls `scenario_number`. Synthetic sources (`dataset.synthetic`) are deterministic, hash-pinned generator output with provider `lake`; they are never downloads. Generator `telco-churn` writes one CSV; generator `shapes-multiclass` writes a class-per-folder PNG tree (stored-deflate PNG bytes, independent of zlib/Pillow) for the built-in `image-multiclass-synthetic` scenario, with per-image hashes relative to that folder so local lake capture and esml-v2 lake ingestion verify the same inventory. Vision leaves are not ESML, so that scenario needs no model number.

Databricks jobs and Azure ML steps require existing reviewed cluster/notebook/compute/environment bindings. AutoML forecasting streaming is not offered as an equivalent to history-aware batch/online forecasting.

See [[Repository-Boundaries]], [[Selection-and-Promotion]], [[Lake-and-Data-Lineage]], [[Orchestration-and-Updates]], [[Packaging-and-Release]] and [[Index]].

Authority: [MLOps and ESML v2](../../v2/30-39/37-mlops.md), [model-factory usage and matrix](../../../usecase_code/50-ml-model-factory/readme.md).
