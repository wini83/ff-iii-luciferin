## v1.6.1 (2027-01-02)

### Fix

- restore CI and Firefly API compatibility (#134)
- **deps**: bump aenum from 3.1.17 to 3.1.18 in the runtime group (#129)

## v1.6.0 (2026-12-11)

### Feat

- **api**: create transactions and improve OpenAPI update discovery (#119)

## v1.5.2 (2026-12-07)

### Fix

- **deps**: bump filelock (#113)

## v1.5.1 (2026-12-02)

### Fix

- **deps**: bump the tooling group with 5 updates (#109)

## v1.5.0 (2026-11-30)

### Feat

- **transactions**: support updating transaction type (#105)
- **accounts**: read historical account balances (#106)

## v1.4.0 (2026-11-25)

### Feat

- **accounts**: list and create accounts and reassign transaction counterparties (#103)

## v1.3.1 (2026-11-22)

### Fix

- **ci**: restrict permissions, pin actions and enforce zizmor audits (#97)

## v1.3.0 (2026-11-22)

### Feat

- **transactions**: support reconciliation state updates (#94)

## v1.2.2 (2026-10-16)

### Fix

- **openapi**: correct invalid release notes parameter in Firefly III 6.7.8 (#78)

## v1.2.1 (2026-09-28)

### Fix

- format demo seed before release (#69)

## v1.2.0 (2026-09-28)

### Feat

- include external ID in simplified transactions (#66)
- expose Firefly III system information (#32) (#64)

## v1.1.0 (2026-09-28)

### Feat

- **ci**: prepare draft releases and publish with API tokens (#60)
- add simplified account refs to transactions and regenerate Firefly III client for API v6.5.5

### Fix

- **openapi**: fetch latest published stable spec from version branches (#53)
- version tag of openapi-gen image

## v1.0.0 (2026-04-09)

### Feat

- add simplified account refs to transactions and regenerate Firefly III client for API v6.5.5

## v1.0.0b5 (2026-01-21)

### Feat

- **domain**: enrich transactions with currency/fx,and type
- **domain**: enrich transactions with currency/fx,and type

### Refactor

- modernize typing hints and clean matcher artifact

## v1.0.0b4 (2026-01-20)

### Refactor

- **client**: add retries, granular timeouts, and pagination logging

## v1.0.0b3 (2026-01-20)

### Fix

- **openapi**: migration to pydantic v2

## v1.0.0b2 (2026-01-08)

### Refactor

- **domain**: model optional notes and category explicitly

## v1.0.0b1 (2026-01-07)

## v1.0.0b0 (2026-01-07)

## v1.0.0a1 (2026-01-07)

### Fix

- **version**: read version from package metadata

## v1.0.0a0 (2026-01-07)

### BREAKING CHANGE

- Fixes #6

### Refactor

- adjusted ci workflow
- adjust mypy scope and CI typecheck target
- rename project to ff-iii-luciferin
- **api**: Update client mapping contract and tests
- **api**: simplify Firefly client updates
- **api**: move firefly client to api layer and re-export helpers
- reo of files
- **openapi**: reo of model files
- added auto-generated firefly models
- **openapi**: add spec, generator makefile, and exclude generated api from tooling
- **examples**: add shared settings and logging; drop py3.11 CI
- migrate FireflyClient to async httpx client

## v0.7.0 (2025-11-16)

### Feat

- **fetch_categories**: added conditional start and end date parameters (for server side filtering)

## v0.6.1 (2025-08-04)

### Fix

- **filter_without_category**: fix

## v0.6.0 (2025-08-04)

### Feat

- **firefly_client**: added category assign

## v0.5.0 (2025-08-03)

### Feat

- **firefly_client**: fetch categories
- add category retrieval

## v0.4.9 (2025-08-02)

### Fix

- **typing**: changed pyproject.toml

## v0.4.8 (2025-07-29)

### Fix

- **SimplifiedTx**: notes added

## v0.4.7 (2025-07-29)

### Feat

- **filter_without_tag**: new function

### Fix

- **SimplifiedTx**: added notes field

### Refactor

- **var**: fixing mypy & pylint issues

## v0.4.6 (2025-07-21)

### Refactor

- black

## v0.4.5 (2025-07-21)

### Fix

- **pyproject**: desc
