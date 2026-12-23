# From one-app generator to cloud solution builder

Each slice ships on its own: engines, screen, tests, a decision record, then a release the owner
approves. Prices, SLA figures and Terraform still come only from the engines.

- [x] **1. First hour.** Region, environment and template on a new design; templates on an empty
  canvas; View, Improve and Export menus; part names people know; search by short and earlier
  names; non-services hidden; wrong Event Grid and Cloud Tasks links removed; prices refreshed.
- [x] **2. Environments.** One design, up to five environments (same size or small), each with its
  own state, names, domain, workflow and figures, over the same modules. Not yet: usage other than
  instance hours is priced as in the design.
- [x] **2b. Suggestions and understanding.** What each of the 600+ services does, search by need,
  matches on the other clouds, and measured suggestions with gains and trade-offs. The architect
  chat uses them: it answers "what am I doing wrong", "why not X" and "what am I missing" from
  measured facts. Not yet: ideas have no prices.
- [x] **3. Google Cloud prices.** Sydney and Melbourne, from the Cloud Billing API. The daily refresh
  needs the key as a repository secret. Not included: spend-based commitments, CDN cache fill.
- [x] **4. Accounts and landing zone.** An account, subscription or project for each environment,
  with guardrails, as a separate root. Not yet: central log storage, staff sign-in, a network hub
  and organization budgets; never applied to a real organization.
- [x] **5. Networking and people.** VPN to an office and sign-in for end users. Not yet: dedicated
  links (they start with an order to a carrier), private access to more services on AWS and Google
  Cloud, and more than one network in a design.
- [x] **6. Data and integration parts.** Search, streaming, warehouse, shared files, container
  registry, workflow and event bus. By hand, and said in the export: Eventarc, a search engine on
  Google Cloud, the Fabric workspace, and mounting shared files.
- [x] **7. Import.** Existing Terraform read in the browser into a design. Not yet: connections,
  parts split over several networks, and importing straight from a cloud account.
- [x] **8. After export.** A Terraform plan shown on the diagram, with drift and a data-loss warning,
  read only in the browser. Not yet: the app does not run a plan or watch for drift by itself.
- [x] **9. Options.** Lowest cost, staying up, and simplest to run, beside the design as it is.
- [x] **10. Team.** Comments on parts, and approval of an exact version before export. Not yet:
  notifications and editing together live.
- [x] **11. Cloud and AI in one design.** An AI model part gives cloud workloads access to a model
  from the AI catalogue, and links to the AI design it serves. Not yet: token costs in a cloud
  design's estimate.
- [x] **11b. The same help for AI designs.** Suggestions, options, comments, approval, patterns to
  start from, measured answers in the chat, and a phone layout. Not yet: environments.
- [ ] **12. Prices beyond Australia.** 19 regions can be chosen; two have prices.
