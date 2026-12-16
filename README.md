# Enterprise Scale Azure Factory (ESAF)

[![Deploy to Azure](https://aka.ms/deploytoazurebutton)](https://portal.azure.com/#blade/Microsoft_Azure_CreateUIDef/CustomDeploymentBlade/uri/https%3A%2F%2Fraw.githubusercontent.com%2Fjostrm%2Fazure-enterprise-scale-ml%2Fportal-125%2Fportal%2Fazuredeploy.json/uiFormDefinitionUri/https%3A%2F%2Fraw.githubusercontent.com%2Fjostrm%2Fazure-enterprise-scale-ml%2Fportal-125%2Fportal%2Fform.json)

> [!NOTE]
> **Deploy to Azure: for a quick test:** For a governed factory use the app, CLI or the Factory API.<a href="./documentation/v2/20-29/24-end-2-end-setup.md"><b> Full setup</b></a>

![Header](documentation/v2/10-19/images/header.png)

![](./documentation/v2/10-19/images/14-eslz-full-1.png)
## Per environment (Dev, Stage, Prod) - zoomed in

See <a href="https://jostrm.github.io/azure-enterprise-scale-ml/architectures/" target="_blank"><b>Architecture library</b></a> for all three designs similar as below.<br>

<p align="center">
<sub><b>ESAF with an external hub</b>, with every Azure resource the factory supports. Select the image for the numbered code templates, and for the designs <b>Standalone - Own Hub</b> and <b>Standalone</b>.</sub>
<a href="https://jostrm.github.io/azure-enterprise-scale-ml/architectures/" target="_blank"><img src="./documentation/v2/20-29/images/esaf-architecture-external-hub.png" width="100%" alt="ESAF with an external hub: the project and common resource groups of the AI Factory with every Azure resource it supports, connected to your hub, Microsoft 365, Power Platform, SharePoint and Fabric."></a><br>
</p>

**Deploy ESAF Agent Chat + live voice, after <a href="./documentation/v2/20-29/24-end-2-end-setup.md"><b> Factory setup</b>**

[![Deploy ESAF Agent Chat to Azure](./portal/agent-chat/deploy-button.svg)](https://portal.azure.com/#blade/Microsoft_Azure_CreateUIDef/CustomDeploymentBlade/uri/https%3A%2F%2Fraw.githubusercontent.com%2Fjostrm%2Fazure-enterprise-scale-ml%2Fmain%2Fportal%2Fagent-chat%2Fazuredeploy.json/uiFormDefinitionUri/https%3A%2F%2Fraw.githubusercontent.com%2Fjostrm%2Fazure-enterprise-scale-ml%2Fmain%2Fportal%2Fagent-chat%2Fform.json)

<a href="[https://jostrm.github.io/azure-enterprise-scale-ml/architectures/](https://github.com/jostrm/azure-enterprise-scale-ml/tree/main/usecase_code/40-agent-factory/40-aifactory-agent)" target="_blank"><img src="./documentation/v2/20-29/images/26-esaf-agent-chat-voice-purple.png" width="100%" alt="ESAF Agent chat"></a>
<br>

Deploys the Foundry agent, knowledge index and private web chat with live voice into an **existing private Dev project**.
Select your prepared Linux VM and project number; region, an unambiguous attached identity and project subscription are automatic.
Standard VM folder/Python paths are used unless you choose **Advanced settings**. Review and create runs the actual deployment.
Requires configured models, Entra sign-in, reader permissions and private connectivity. A created Factory is a pre-requisite.
[Prerequisites and portal inputs](./documentation/v2/quickstarts/04-first-agent-chat.md#deploy-agent-chat-from-the-azure-portal).

# Enterprise Scale Azure Factory - Elevator explanation
<p align="center">
<b>Private, WAF-aligned full stack landing zones with AI on Azure, used since 2019.</b><br>
Governed Microsoft Foundry, Azure Machine Learning and up to <b>+54</b> Azure resources for full-stack development, isolated across Dev, Stage and Prod environments. See <a href="https://jostrm.github.io/azure-enterprise-scale-ml/resources/" target="_blank"><b>Resources Library</b></a><br>
<a href="usecase_code/readme.md">147 reusable usecase templates</a> via "agent-factory" and "ml-factory", compatible with the automated setup of the landing zones by the Azure factory. See <a href="https://jostrm.github.io/azure-enterprise-scale-ml/code-templates/" target="_blank"><b>Code Template Library</b></a>
<br>A template way of working &amp; Project way of working - <b>plug and play</b>.
</p>

[![Use case showcase: Azure Data Factory pipeline graph, Azure Databricks notebook code, Azure Machine Learning pipeline graph, Fabric Data Agent inventory reply and ESAF Agent Chat reply.](documentation/images/usecase-showcase-banner.png)](documentation/images/usecase-showcase-banner.png)

*Explore [use case templates](usecase_code/readme.md) for DataOps, MLOps and GenAI. Captured example UIs, not deployment certification; select the banner to enlarge.*

<table>
<tr>
<td width="50%" rowspan="2" valign="top">
<div align="center"><a href="./documentation/v2/10-19/10-factory-onion-architecture-v2.md"><img src="./documentation/v2/10-19/images/10-factory-onion-architecture-v2.gif" width="72%" alt="AI Factory onion architecture: five layers from the SDK to Azure Resource Manager, with the time spent in each layer"></a></div>
<sub><b>Architecture</b> · Onion layers: five ways to deploy: Choose either Azure portal, Factory API/SDK/Pipelines/Bicep. See time spent per layer</sub><br><br>
<a href="./documentation/v2/10-19/11-architecture-diagrams.md"><img src="./documentation/v2/10-19/images/10-two-architectures-v2-small.png" width="100%" alt="AI Factory architectures: each team gets its own private floor with architecture 01 or 02"></a><br>
<sub><b>Project architectures</b> · a private floor per team, services on or off</sub>
</td>
<td width="50%" valign="top">
<a href="./documentation/v2/30-39/37-mlops.md"><img src="./documentation/v2/10-19/images/concepts/mlops.gif" width="100%" alt="MLOps: versioned data, training, evaluation, registration, approved release and monitoring"></a><br>
<sub><b>MLOps</b> · from versioned data to a monitored model</sub>
</td>
</tr>
<tr>
<td width="50%" valign="top">
<a href="./usecase_code/40-agent-factory/readme.md"><img src="./documentation/v2/10-19/images/concepts/dataops-rag.gif" width="100%" alt="GenAIOps: DataOps and retrieval-augmented generation with permitted, cited evidence"></a><br>
<sub><b>GenAIOps</b> · governed knowledge, grounded answers</sub>
</td>
</tr>
</table>

- **One governed lifecycle.** Create a factory, add scale sets and projects, update or delete them through one reviewed API: CLI, Python SDK, wizards or an Azure Function.
- **Private by design.** Hub-spoke or Virtual WAN, private endpoints and DNS, isolation per team, Bicep through GitHub Actions or Azure DevOps.
- **Operating models included.** DataOps, MLOps and GenAIOps templates that run on the secure infrastructure, with [+147 usecase templates to choose from](usecase_code/readme.md).
- **Subscription vending (auto).**: Choose 1 team per Subscription/LZ or Multiple teams (e.g.Hackathons,Sandbox)
submodule 
- "<b>Dare to delete"</b> | "Project based"  | "Ops: Dev,Stage,Prod" |"Secure from day one" |"Battle tested since 2019 | Only GA:No AVD,AZD


<p align="center">
<a href="./documentation/v2/20-29/24-end-2-end-setup.md"><b>Set up</b></a> &nbsp;·&nbsp;
<a href="./documentation/v2/10-19/10-factory-onion-architecture-v2.md"><b>Architecture</b></a> &nbsp;·&nbsp;
<a href="./documentation/v2/10-19/22-lifecycle-azure-function.md"><b>Lifecycle API</b></a> &nbsp;·&nbsp;
<a href="./usecase_code/40-agent-factory/readme.md"><b>Agent Factory</b></a> &nbsp;·&nbsp;
<a href="./usecase_code/50-ml-factory/readme.md"><b>ML Factory</b></a> &nbsp;·&nbsp;
<a href="./documentation/v2/README.md"><b>Documentation</b></a><br>
<sub>MLOps and GenAIOps from the AI Factory you get from the Agent Factory and ML Factory</sub>
</p>

---

# Welcome

Welcome to the official `Enterprise Scale Azure Factory` repository.<br>
This AI landing zone, est 2019, and is WAF aligned. It has been designed and used since 2019 for Azure Public Cloud but can be leveraged in the Azure Government and Sovereign Cloud, by configuration. This is an application landingzone that works both with VWAN Hub or a traditional Hub/Spoke<br>

It is an enterprise scale solution for deploying End-2-End scenarios, into multiple isolated environments (Dev,Stage,Prod) with private networking in Azure. You may optionally add/remove services such as Azure Machine learning, AI Search or other services.

This `Enterprise Scale Azure Factory` repo is a plug and play solution that automates the provisioning, deployment, and management of Azure projects with AI a template way of working.
- Full stack ready landing zones with templates for DataOps, MLOps, GenAIOps to get an enterprise scale environment.

The deployed features follow [Microsoft's Well-Architected Framework WAF](https://learn.microsoft.com/en-us/azure/well-architected/ai/personas) to establish an isolated infrastructure intended to assist in moving from a Proof of Concept state to a production-ready application. It also includes templates for DataOps, MLOps and GenAIOps, compatible with the secure infra setup.

## The ESAF *Application Landingzones*: CONCEPTS & DESIGN: Differentiators? 
- The Azure Factory wraps multiple environments together: Dev, Stage, Prod, per team, called `Azure Factory project`.
- The Azure Factory sets up 1 to 3 AI Application Landing Zones per `Azure Factory project` and `project team` (a team assigned to a project).
- The Azure Factory scales with Azure Subscriptions, we call `scale sets`, each team their own scaleset (3 Subscriptions = Application Landingzones)
- Each Factory project (with its landingzones) is divided in two parts: COMMON & PROJECT specific, on resource group level - since required to align with WAF & CAF: 
    - `WAF Cost optimization`: Reuse networking and common artifacts, across services in an architecture used by the `use case` and team
    - `WAF Security`: `Least privileged access` since the end-users does not need to have access on certain networking resources and other artifacts. `Granular security`
    - `Operations`: `Reusing` common artifacts also makes it easier to operate, such as `Centralized Monitoring & Logging`, `Common security` separated from granular `Role Specific Access`.
    - See full [Documentation](./documentation/readme.md) for more info
- The Azure Factory is designed, with its own compatible TEMPLATES for DataOps, MLOps, GenAIOps ( to avoid the challenges of incompatible security, etc)
- Each `Factory project` can `add or remove +34 Azure services` - e.g. **Not only** the GenAI part of a solution, but also to avoid the challenges of incompatible security with ease and full automation of creating an End-2-End solution with 100% private networking for:
        - Full AI: Both GenAI (Foundry) and Machine Learning (Azure Machine Learning, Azure Databricks)
        - Front-End (UI, Caching)
        - Back-End (Databases)
        - Integration (LogicApps, APIM, Eventhubs) 
        - Soveregnity: On-premises link via Azure Arc to Azure Machine Learning, Kubernetes, for Sovereign Cloud purposes. 

> [!NOTE]
> Since *Well-architected Framework* does not recommend using the Azure Developer CLI (`AZD`) for production purposes (or other dev/preview technology such as Azure Verified Module(`AVM`), we removed those, to only use GA `Azure CLI` with orchestrator pipelines in `Github Actions`or `Azure Devops pipelines`, or direct BICEP, ARM execution.
> Also both a Managed Identity and Service principal is created for your team, to be able to automate the full **GenAIOps process** (via the GenAIOps template)

The *Factory project* can have 1 or many resources *ENABLED=True* to get a *GenAI* with *Machine Learning* baseline architecture automated in ~40min with resources: **Microsoft Foundry, AI Search, Azure Machine Learning, Databricks** + 2 Storage accounts, Keyvault, Monitoring, Dashboards, Private networking - optionally hybrid mode with public user access. <br>
Via *Factory feature flags* you can add optional resources, re-run the Github action workflow (or Azure Devops pipeline) - to incrementally build your solution (e.g start without front-end in PoC). 

# + 54 Azure resources (on top of all platform related) for project teams
The +54 resources a team can add via "enable" config, such as **ARCHITECTURES** seen in the image below: 
- **AI related**: Microsoft Foundry, Azure OpenAI (standalone), Azure Machine Learning, Azure Databricks Bing Grounding, AI Search (on/off), Azure Speech, Azure Vision
- **Front end/Backend hosting**: Azure ContainerApps, Azure Webapp/function, AKS (fully private, and Azure Arc enabled)
- **Data & Databases**: Azure Cosmos DB, Elastic search, MongoDB, Azure SQL Database, PostgreSQL Flexible server, Azure cache for Redis, Azure Managed Redis (AMR)
- **Integration & ELT/ETL/Streaming**: Logic Apps, Azure Datafactory, Databricks, EventHubs, APIM - AI Gateway Hub(integration & IaC), Microsoft Onelake (integration: Snowflake, S3, etc)
- **Includes two setup modes:** *Fully private AI factory* or *Standalone AI Factory* (VPN, IP whitelist, Bastion, or Hybrid access)
- **Supports both Github Actions or Azure Devops** as orchestrator to kick-off network calculation and the IaC (BICEP)

Besides above, resources for **connevity & security** is also OPTINALLY added:

- **Protect**: Defender, Defender for AI, Application Gateway (WAF)
- **Connect**: Private Endpoints, Private DNS Resolver, Private DNS Zones, Azure VPN Gateway,APIM
- Native Azure Dashboards
- Custom Azure Dashboards (workbooks)

Besides above, optionally, automation exists for
- Factory Agent Chat
- Factory MCP Server
- Factory UX: Configuration Wizard, Governance, Observability
- Azure AI gateway (new SKU) integration

<p align="center">
- Docs: <a href="https://jostrm.github.io/azure-enterprise-scale-ml/code-templates/" target="_blank"><b>Code Template Library</b></a> - with <b>search and filter</b> template by type<br>
- Docs: <a href="https://jostrm.github.io/azure-enterprise-scale-ml/resources/" target="_blank"><b>Resources Library</b></a> - to see what Azure Resources you can use plug-and-play, in categories.<br>
- Docs: <a href="https://jostrm.github.io/azure-enterprise-scale-ml/architectures/" target="_blank"><b>Architecture library</b></a> Azure Resources connected with <b>Teams, Copilot, Fabric, Sharepoint</b> and which <b>Code template</b> to use.
</p>

<p align="center">
<a href="./documentation/v2/20-29/24-end-2-end-setup.md"><b>Set up Factory</b></a> &nbsp;·&nbsp;
<a href="./documentation/v2/20-29/26-update-AIFactory.md"><b>Update</b></a> &nbsp;·&nbsp;
<a href="./environment_setup/install_config_wizard/readme.md"><b>Configure</b></a> <br>
<a href="./documentation/v2/10-19/10-factory-onion-architecture.md"><b>Architecture</b></a> &nbsp;·&nbsp;
<a href="./documentation/v2/10-19/22-lifecycle-azure-function.md"><b>Lifecycle API</b></a> &nbsp;·&nbsp;
<a href="./usecase_code/40-agent-factory/readme.md"><b>Agent Factory</b></a> &nbsp;·&nbsp;
<a href="./usecase_code/50-ml-factory/readme.md"><b>ML Factory</b></a><br>&nbsp;·&nbsp;
<a href="./documentation/readme.md"><b>Documentation - Full</b></a>
<a href="https://jostrm.github.io/azure-enterprise-scale-ml/"><b>Documentation - Quick</b></a>
</p>

![ESAF architectures](./documentation/v2/10-19/images/10-two-architectures-v2.png)
*Figure*: Each team in the AI Factory, have their own *floor* with 1-55 resources, optinally to get above architectures. Each team can own multiple floors. You may *turn ON/OFF* Azure resources to remove cost. Easy to turn on again.

> [!TIP]
> **Tip**: Use the [github.com/azure/enterprise-scale-aifactory](https://github.com/azure/enterprise-scale-aifactory) for stable releases of this accelerator - to get a bootstrapped repo (as a mirror repo, or "bring your own repo"). [ESAF on github.com/azure](https://github.com/azure/enterprise-scale-aifactory). This bootstraps a repo for you - using this as a submodule repo.
>

## Public links - AI Factory in CAF, WAF and customer examples
-	`AI factory - (Company: Epiroc)` - Microsoft Customer Story-Epiroc advances manufacturing innovation with AI Factory creating data heaven
    - [Microsoft Customer Story-Epiroc advances manufacturing innovation with AI Factory creating data heaven
    ](https://customers.microsoft.com/en-us/story/1653030140221000726-epiroc-manufacturing-azure-machine-learning)

-	`Microsoft: AI Factory (CAF/MLOps)` documentation : Machine learning operations - Cloud Adoption Framework | Microsoft Learn
    - https://learn.microsoft.com/en-us/azure/cloud-adoption-framework/ready/azure-best-practices/ai-machine-learning-mlops#ai-factory-for-organization-machine-learning-operations

-	`Microsoft: AI Factory (Well-architected framework, AI workload)` WAF AI workload - Well-architected Framework | Microsoft Learn
    - https://learn.microsoft.com/en-us/azure/well-architected/ai/personas

-   `AI factory` - Technical BLOG
    - https://techcommunity.microsoft.com/t5/ai-machine-learning-blog/predict-steel-quality-with-azure-automl-in-manufacturing/ba-p/3616176

<details>
  <summary><b>Documentation & Microsoft Fabric</b></summary>

# Documentation: 
The [Documentation](./documentation/readme.md) is organized around ROLES via Doc series. 

| Doc series | Role | Focus | Details|
|------------|-----|--------|--------|
| 10-19 | `CoreTeam`|`Governance`| Setup of AI Factory. Governance. Infrastructure, networking. Permissions |
| 20-29 | `CoreTeam` | `Usage`| User onboarding & AI Factory usage. DataOps for the CoreTeam's data ingestion team |
| 30-39 | `ProjectTeam` | `Usage`| Dashboard, Available Tools & Services, DataOps, MLOps, Access options to the private AIFactory |
| 40-49 | `All`|`FAQ`| Various frequently asked questions. Please look here, before contacting an ESML AIFactory mentor. |

It is also organized via the four components of the ESML AIFactory: 

| Component | Role| Doc series
|-----------|--------|----|
| 1) Infra:AIFactory | CoreTeam | 10-19 |
| 2) Datalake template | All | 20-29,30-39 |
| 3) Templates for: DataOps, MLOps, *GenAIOps | All | 20-29, 30-39 |
| 4) Accelerators: ESML SDK (Python, PySpark), RAG Chatbot, etc  |ProjectTeam | 30-39 |

[LINK to Documentation](./documentation/readme.md)

## Microsoft Fabric
You can optionally setup an arhcitecture with Microsoft Fabric, as below:
![ESML flavour](./documentation/v2/10-19/images/11-services-highlevel-esml_fabric.png)

This repo has multiple usecase code examples, with Fabric IQ from Foundry.

</details>

<details>
  <summary><b>Background: How the accelerator started 2019</b></summary>

# BACKGROUND - How the accelerator started 2019
ESML stands for: Enterprise Scale ML. 

This accelerator was born 2019 due to a need to accelerate DataOps and MLOps. 

The accelerator was then called ESML. We now only call this acceleration ESML, or project type=ESML, in the Enterprise Scale AIFactory

## THE Challenge 2019
Innovating with AI and Machine Learning, multiple voices expressed the need to have an `Enterprise Scale AI & Machine Learning Platform` with `end-2-end` turnkey `DataOps` and `MLOps`.
Other requirements were to have an `enterprise datalake design`, able to `share refined data across the organization`, and `high security` and robustness: General available technology only, vNet support for pipelines & data with private endpoints. A secure platform, with a factory approach to build models. 

`Even if best practices exists, it can be time consuming and complex` to setup such a `AI Factory solution`, and when designing an analytical solution a private solution without public internet is often desired since working with productional data from day one is common, e.g. already in the R&D phase. Cyber security around this is important. 
-	`Challenge 1:` Marry multiple, 4, best practices
-	`Challenge 2:` Dev, Test, Prod Azure environments/Azure subscriptions
-	`Challenge 3:` Turnkey: Datalake, DataOps,  INNER & OUTER LOOP MLOps
Also, the full solution should be able to be provisioned 100% via `infrastructure-as-code`, to be recreated and scale across multiple Azure subscriptions, and `project-based` to scale up to 250 projects - all with their own set of services such as their own Azure machine learning workspace & compute clusters.

![](./esml/images/esml-s02e01-challenge.png)

## THE Strategy 2019
To meet the requirements & challenge, multiple best practices needed to be married and implemented, such as: `CAF/WAF, MLOps, Datalake design, AI Factory, Microsoft Intelligent Data Platform / Modern Data Architecture.`
![](./esml/images/esml-s02e01-the-solution.png)
An open source initiative could help all at once, this open-source accelerator Enterprise Scale ML(ESML) -  `to get an AI Factory on Azure`

## THE Solution 2019 - TEMPLATES & Accelerator
`ESML` provides an `AI Factory` quicker (within 4-40 hours), with 1-250 ESMLProjects, an ESML Project is a set of Azure services glued together securely.
-	`Challenge 1 solved:` Marry multiple, 4, best practices
-	`Challenge 2 solved:` Dev, Test, Prod Azure environments/Azure subscriptions
-	`Challenge 3 solved:` Turnkey: Datalake, DataOps,  INNER & OUTER LOOP MLOps
`ESML marries multiple best practices` into one `solution accelerator`, with 100% infrastructure-as-code

### IaC & MLOps TEMPLATES 2019: Templates for PIPELINES in project type ESML
Same MLOps template can be used, since Azure Machine Learning pipelines supports DatabricksSteps, SynapseSparkStep/Fabric.

The below is how it looked like, when ESML automated both the infrastructure, and generating Azure machine learning pipelines, with 3 lines of code. 

TRAINING & INFERENCE pipeline templates types in ESML AIFactory that accelerates for the end-user. 
- 0.1% percentage of the code to write, to go from R&D process, to productional Pipelines: 

![](./esml/images/23_esml_pipeline_overview_intro.png)

</details>

# Contributing to Enterprise Scale Azure Factory?
This repository is a push-only mirror. Ping Joakim Åström for contributions / ideas. 

Since "mirror-only" design, Pull requests are not possible, except for ESML admins. See LICENCE file (open source, MIT license) 
Speaking of open source, contributors: <br>
- Credit to `Marta Boryczko` for contributing with testing and designing extensions such as BYOSubnets, BYOAse. 
- Credit to `Sven Sowa` for contributing to the Powershells script to add all `private DNS zones to HUB` (essential automation when not running in standalone mode)
- Credit to `Christofer Högvall` for contributing! (kudos to the Powershell script, to enable Resource providers, if not exists)
    - `azure-enterprise-scale-ml\environment_setup\aifactory\bicep\esml-util\26-enable-resource-providers.ps1`
- Credit to `Sofara Zoentsoa` for contributing to the Github Actions translation from ADO pipeline for ESML-project type
- Credit to `Kim Berg` and `Ben Kooijman` for contributing! (kudos to the ESML IP calculator and Bicep additions for ESML-project type)
