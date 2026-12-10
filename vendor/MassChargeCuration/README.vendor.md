# vendor/MassChargeCuration

Vendored copy of **MassChargeCuration** (MCC), an automated mass-and-charge
curation tool for metabolic models.

- Upstream: https://github.com/Biomathsys/MassChargeCuration
- Citation: Mostolizadeh R, Mier F, Dräger A. 2026. MCC: automated mass and
  charge curation at the genome scale applied to C. tuberculostearicum.
  Microbiol Spectr 14:e03200-24. https://doi.org/10.1128/spectrum.03200-24
- License: **LGPLv3** (see `LICENSE.md` inside this directory).

## Why vendored

MCC is not published on PyPI and its only install path is a GitHub git-clone,
which is unreliable on networks where GitHub is intermittently blocked.
Vendoring the ~15 MB source lets `setup.sh` install MCC from this local copy
with no network access.

MCC is a **separate, unmodified third-party component** licensed LGPLv3; it is
installed as its own package and is not merged into gemflow's MIT-licensed code.
