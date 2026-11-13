# Consortium examples

Edit the model paths (and optionally the medium CSV) and run:

```bash
gemflow community --config examples/consortia/bsub_llac.yaml
gemflow community --config examples/consortia/sc1_mc3.yaml
```

Configuration is data, not code:

- `members`: tag + SBML path; tags are arbitrary and used in policies.
- `medium.mode`: `auto`, `union`, `intersection`, `csv`, `explicit`.
- `objective`: `sum` (competition/cooperation) or `balanced` (equal μ).
- `policies.seal_uptake`: a member cannot take up listed compounds (`organic` = non-inorganic).
- `policies.seal_external`: close external H2/formate exchanges.
- `policies.couplings`: couple a member's biomass to a product with a yield.

If `simulate` returns zero or infeasible, inspect `policy_report` and the
`community_model.xml` first; do not tune the yield blindly.
