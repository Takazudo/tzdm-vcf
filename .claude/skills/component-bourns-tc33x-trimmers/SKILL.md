---
name: component-bourns-tc33x-trimmers
description: "Resolve the exact Bourns TC33X-2-103E 10 k SCALE trimmer (LCSC C719176): identity, order codes, pins, limits, project nets and open checks. Use whenever TC33X-2-103E, its footprint, a substitution or bring-up is relevant."
---

# Bourns TC33X-2-103E evidence owner

Run `pnpm circuit:check`, read every local JSON record, and cite fact/source IDs with conditions and exact locators. Keep each record aligned with its inventory line and direct-routing fixture. Preserve `SOURCE UNAVAILABLE`, `UNSOURCED` and `NEEDS BENCH`; never replace exact-orderable evidence with memory, family data or same-name vendor data. A datasheet does not qualify procurement, physical fit or the circuit.

## Human component reference

- [rec-tc33x-2-103e](/docs/components/records/tc33x-2-103e/): Bourns TC33X-2-103E (3 mm SMD trimmer)

See the [component catalog](/docs/components/catalog/) and [cross-component rules](/docs/components/integration/). The generated pages project only records selected in `circuit/publication/selection.json`; these JSON files remain the evidence source.

## Open review points

- The track is specified to +/-25 %. With a low one, SCALE may not reach one octave per volt for a chip far below 31 mV per dB. Change the 63.4 k resistor then.
