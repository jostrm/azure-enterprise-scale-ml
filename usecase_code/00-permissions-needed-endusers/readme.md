# End-user permissions for AI Factory agents

An assigned user should be able to sign in on day one without waiting for an administrator to approve the app, and see only the data they are allowed to read. For a hosted app, have the Entra administrator review its permissions **before inviting users**. Consent lets the app request a token; it does not grant the user access to the underlying data.

## What a hosted app can request at sign-in

The [Voice Sales template](../40-agent-factory/40-foundry-voice-sales--from-fabric/readme.md) runs locally and uses the signed-in user's Azure CLI credentials. If you build a **hosted web app** using App Service Authentication (EasyAuth) to call Foundry as each user, its sign-in request can include the scopes below. These are an example for that design, **not a permission list for every template**.

| Resource | Scope | What approval allows |
|---|---|---|
| Microsoft identity platform / Graph | `openid` | Sign in and identify the user to the app. |
| Microsoft identity platform / Graph | `profile` | Supply basic profile claims for the **signed-in user**, not read every user's profile. |
| Microsoft identity platform / Graph | `offline_access` | Allow the client to renew previously granted delegated access. It does not grant access to more data or bypass Conditional Access. |
| Foundry | `https://ai.azure.com/user_impersonation` | Allow the app to call **Foundry as the employee**. This is not a Microsoft Graph permission and does not grant the employee new Fabric rights. |

Microsoft [hosts the OpenID Connect sign-in scopes on Graph](https://learn.microsoft.com/en-us/entra/identity-platform/scopes-oidc#openid-connect-scopes). Seeing those scopes in a consent request does **not** mean the app needs to look up users or groups in the Graph directory API. If an app authorizes users from a signed group claim alone, it must deny access when the required membership cannot be verified. Do not add `User.Read.All`, `Group.Read.All`, or `Directory.Read.All` just because the sign-in page says **Approval required**.

## Template comparison

Find the template and the way you plan to run it. Two tools in the same agent can use different identities: for example, a Fabric query can run as the user while a search query runs as the project.

- **On behalf of user = True** means the employee's identity reaches the downstream authorization check. This includes direct user credentials and forwarding a user token; it does not necessarily mean a server performs the OAuth On-Behalf-Of token exchange. **False** means the service sees a workload or application identity instead. A frontend can still require Entra sign-in when this column is False.
- **Graph-hosted scopes needed** describes permissions requested by the template for the stated path. **None specified** does not mean anonymous access: Azure CLI, Playground, or a managed connector may handle its own sign-in. Setup permissions belong to the administrator or deployment tooling, not to employees using the running agent. **MI** means managed identity; **KB** means knowledge base.

| Template / execution path | Authentication and downstream access | Direct Microsoft Graph use | Graph-hosted scopes needed | On behalf of user (true/false) |
|---|---|---|---|---|
| **40 - Voice Sales, local template** | One trusted local instance per OS user. Azure CLI obtains that user's Foundry and Fabric tokens; there is no hosted web login. | No direct Graph sales query. | None specified by the template. | **True** - direct CLI user |
| Hosted Foundry web app (design example, not the local template) | Each user signs in via EasyAuth and the backend calls Foundry with that user's delegated token. | No directory lookup is needed for this design. | **`openid`, `profile`, `offline_access`** in the example above. `user_impersonation` belongs to Foundry. | **True** for the Foundry call |
| 40 - ESAF Agent | Browser requests the Agent API's own `access_as_user`. Backend checks user/project grants, then uses its MI for Foundry, Search and cost calls. | Optional registration helper at setup; not ordinary chat or costs. | None specified for standalone chat. `access_as_user` is not a Graph scope. | **False** downstream |
| 40 - ESAF Agent v2 | Placeholder, no runnable implementation. | N/A | N/A | **N/A** |
| 41 - Single agent: prompt | Caller invokes Foundry; tools retrieve from a project corpus, review supplied evidence, or consult public documentation. | No runtime Graph call. | None specified. | **False** for private retrieval |
| 41 - Single agent: all six hosted frameworks | Hosted runtime identity calls the model and participant agents. | No runtime Graph call. | None specified. | **False** |
| 42 - Multi-agent | Hosted coordinator uses its runtime identity for the knowledge, reviewer and synthesis steps. | No runtime Graph call. | None specified. | **False** |
| 42 - Multi-agent Fabric IQ | Fabric inventory uses a `UserEntraToken` connection; the Foundry IQ/Search branch uses project MI. | No direct Graph query on either path. | None specified; a Fabric token is not a Graph token. | **True** for Fabric; **False** for Search |
| 43 - Data ingestion | Operator configures the pipeline. Data Factory or the worker copies data; Search indexes and Foundry retrieves using service identities. | No runtime Graph call. | None specified. | **False** for pipeline execution |
| 43 - Fabric and SharePoint data sources | Configured SharePoint and Fabric tools use the caller's access. | No direct Graph client in the sample's query code. | None explicitly requested by the sample; review the managed connector's consent separately. | **True** for those sources |
| 43 - Foundry IQ and uploaded documents | Interactive upload can use the user's credential. The KB retrieves via project identity; `users/<user>/` is a folder name, **not an access boundary**. | No direct Graph query. | None specified. | **True** for user upload; **False** for KB retrieval |
| 44 - Azure MCP inventory | Foundry project identity calls MCP; the server's MI lists resources in the approved resource group (RG). | Optional privileged identity preparation, not inventory queries. | None at query time; separate operator permissions for setup. | **False** |
| 45 - AI Factory MCP Gateway | Project, AI Gateway or APIM identity calls MCP with the MCP API's `AiFactory.Mcp.Read` app role. | Admin can use Graph to assign that role. | None at runtime. The documented admin assignment uses `Application.Read.All` and `AppRoleAssignment.ReadWrite.All`. | **False** |
| 45 - RAG agent | Data Factory copies an approved source, Search indexes it, and Foundry's project identity retrieves it. The original reader's lake ACL is not checked per question. | No runtime Graph call. | None specified. | **False** |
| 46 - Factory Chat Agent deployment | Publishes a prompt agent and function definitions; the calling backend must authenticate the user, authorize the project and run the tools. | No Graph requirement in those definitions. | None specified by the publisher. | **N/A** - determined by the executor |
| 47 - ESAF live voice | Same Agent API login as ESAF. Backend MI calls Voice Live. "Delegated voice" routes a question to the answer service; it is not user impersonation. | Registration setup only. | None specified at runtime. | **False** downstream |
| **48 - ADLS ACL: S09 folder demo** | Search receives the user's Search token in `x-ms-query-source-authorization`, separately from the service credential. Direct ADLS reads use the user's Storage token. | **No app Graph lookup** on this path. | **None specified.** Search and Storage tokens, not directory permissions, are needed. | **True** |
| 48 - Protected split-table sales pipeline | App verifies that Graph, Search and Storage tokens belong to the same user. Search trims results; the calculator reads source files as that user. | **Yes:** `/me` and `/me/transitiveMemberOf` for the user's ID and group IDs. | Delegated **`User.Read`** is the [documented minimum for the signed-in user's memberships](https://learn.microsoft.com/en-us/graph/api/user-list-transitivememberof?view=graph-rest-1.0). | **True** |
| 48 - Optional SharePoint permission sync | A separate sync identity scans source permissions for mirroring; it is not the employee asking a question. | **Yes:** SharePoint permission scanning. | **`Sites.FullControl.All`** for the documented scanner. Not needed for S09 or ordinary sales queries. | **False** for the querying employee |
| 48 - Synthetic Playground retrieval | Project identity retrieves an approved synthetic corpus without personal file-ACL filtering. | No Graph query for retrieval. | None specified. | **False** |
| 48 - Single-user operator preview | Checks the configured operator, then uses that operator's credentials. Cannot demonstrate isolation between employees. | **Yes:** Graph `/me`. | Delegated **`User.Read`** for own-profile lookup. | **True** - operator only |
| 49 - ML churn training | Local tools use the CLI operator. The hosted agent and ML jobs use configured workload identities; approval of a plan is not impersonation. | No runtime Graph call in the reviewed ML path. | None specified by the template. | **True** for direct local user calls; **False** for hosted/job execution |

### Choosing the right access model

- **Fabric data per employee:** Use a user-token connection. Sharing the web app with a group does not grant access to the Fabric data agent, workspace, semantic model or underlying rows. Test those permissions separately.
- **ADLS documents per employee through AI Search:** The [ADLS permissions example](https://github.com/jostrm/azure-enterprise-scale-ml/tree/main/usecase_code/40-agent-factory/48-rag-with-splitted-tables-acl-adlsgen2) indexes file access control lists (ACLs) and supplies the user's Search token on each protected query. Test with a reader who can open one file but not another, without a broad Storage role that bypasses those ACLs.
- **ESAF project costs:** The [ESAF Agent](https://github.com/jostrm/azure-enterprise-scale-ml/tree/main/usecase_code/40-agent-factory/40-aifactory-agent) requires both `factory.read` and `cost.read` for the user's project. It limits cost queries to the configured project RG or an explicitly allowed shared RG. Azure Cost Management sees the **backend identity**. Removing a user's Azure role does not automatically revoke their ESAF app grant; update the grant when project membership changes.

## Before inviting users to a hosted app

1. **Identify the app.** In **Entra ID > App registrations > All applications**, match the client ID, not just the display name. Verify the tenant, ownership and registered HTTPS redirect URI. For App Service EasyAuth, the Web redirect URI ends in `/.auth/login/aad/callback`.
2. **Pre-approve only what the app needs.** Under **API permissions**, review the **whole permission list** for this client. An authorized Entra administrator can [grant admin consent for the tenant](https://learn.microsoft.com/en-us/entra/identity/enterprise-apps/grant-admin-consent) before anyone signs in. Confirm the grants under **Enterprise applications > [app] > Permissions > Admin consent**. Azure subscription Owner is not an Entra consent role.
3. **Restrict who can sign in.** If the app is for a project team, set **Enterprise applications > [app] > Properties > Assignment required?** to **Yes** and assign the team under **Users and groups**. If the app also checks a signed group claim, configure it separately. [Group-based app assignment](https://learn.microsoft.com/en-us/entra/identity/enterprise-apps/assign-user-or-group-access-portal) requires Entra P1/P2 and does not expand nested group assignments.
4. **Grant data access separately.** Give each user or authorized group only the Foundry, Fabric and source permissions its job requires. Consent lets the app act *as* an employee; it neither grants that employee data access nor makes an administrator's access inheritable.
5. **Keep the onboarding contract stable.** A new client ID, API or scope requires review before release. MFA, device compliance and Conditional Access still apply after consent. If **Approval required** persists, compare the actual tenant, client ID, resource and scopes with the effective admin grant. Do not broaden Graph access or substitute a shared credential to bypass customer policy.

### Check access with ordinary user accounts

| Test with ordinary, non-admin accounts | Expected result |
|---|---|
| Assigned employee who has never used the app, with access to a known Fabric result | Normal sign-in/MFA, **no admin-consent request**, and the permitted result. |
| Second assigned employee without access to the same protected data | Can sign in, but cannot obtain the protected result, including through citations or voice. |
| Employee not assigned to the app | Cannot access the hosted app. |
| For ESAF costs: project A reader asks for project B's RG | Denied unless explicitly authorized for the target scope. Verify revocation when access is removed. |
