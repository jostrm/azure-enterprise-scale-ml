# streaming

<table>
<tr>
<td width="50%"><a href="../../images/azure-ml-banner.png"><img src="../../images/azure-ml-banner.png" width="100%" alt="Azure Machine Learning training pipeline, job history and model registry"></a></td>
<td width="50%"><a href="../../images/databricks-banner.png"><img src="../../images/databricks-banner.png" width="100%" alt="Azure Databricks training notebook, shared notebook library and experiments"></a></td>
</tr>
</table>

*Shared model-development tooling; the streaming runtime is not shown. These captures do not imply continuous training or support for every route. Select a banner to enlarge.*

**Purpose:** Process arriving events continuously or in micro-batches.

**Owner:** User-facing examples.

**Edit/run guidance:** Customize project copies and their configuration; do not duplicate shared engine code.

**Status:** Executable notebook templates exist for 40 of 42 leaf combinations below; each leaf README lists its route, prerequisites and limitations. Unsupported leaves explain why and name the supported alternative.

[Scenario configuration](../../user-config/model/scenarios/readme.md) | [Shared execution code](../../accelerator/readme.md) | [Start here](../../readme.md)

## References and examples

# Streaming use cases

Process events from Azure Event Hubs using Azure Databricks Structured Streaming or Azure Stream Analytics with a supported model inference integration. Produce near-real-time results and optionally save them to storage. Streaming inference does not necessarily imply continuous model training.
