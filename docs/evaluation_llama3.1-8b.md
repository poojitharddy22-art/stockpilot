# StockPilot evaluation - model `llama3.1:8b`

## A. Tool accuracy (no model involved)

**34/34 checks passed (100%)**

Average demand estimate is +6% versus the truth (the tool plans for the higher of its two averages on purpose, so it leans high).

| Check | Result | Detail |
|---|---|---|
| status of TS-RED-M | PASS | expected urgent, got urgent |
| status of TS-WHT-M | PASS | expected ok, got ok |
| status of HD-GRY-L | PASS | expected ok, got ok |
| status of DJ-BLU-M | PASS | expected overstocked, got overstocked |
| status of JN-SLM-32 | PASS | expected reorder_soon, got reorder_soon |
| status of JN-RLX-34 | PASS | expected ok, got ok |
| status of SN-WHT-9 | PASS | expected urgent, got urgent |
| status of SN-BLK-9 | PASS | expected urgent, got urgent |
| status of BT-TAN-8 | PASS | expected dead_stock, got dead_stock |
| status of SC-LIN-OS | PASS | expected reorder_soon, got reorder_soon |
| status of BG-CNV-OS | PASS | expected ok, got ok |
| status of CP-BLK-OS | PASS | expected ok, got ok |
| rising-demand flag of TS-RED-M | PASS | expected False, got False |
| rising-demand flag of TS-WHT-M | PASS | expected False, got False |
| rising-demand flag of HD-GRY-L | PASS | expected False, got False |
| rising-demand flag of DJ-BLU-M | PASS | expected False, got False |
| rising-demand flag of JN-SLM-32 | PASS | expected False, got False |
| rising-demand flag of JN-RLX-34 | PASS | expected False, got False |
| rising-demand flag of SN-WHT-9 | PASS | expected False, got False |
| rising-demand flag of SN-BLK-9 | PASS | expected False, got False |
| rising-demand flag of BT-TAN-8 | PASS | expected False, got False |
| rising-demand flag of SC-LIN-OS | PASS | expected True, got True |
| rising-demand flag of BG-CNV-OS | PASS | expected False, got False |
| rising-demand flag of CP-BLK-OS | PASS | expected False, got False |
| demand estimate of TS-RED-M | PASS | true 6.7/day, estimated 6.6/day (1% off) |
| demand estimate of TS-WHT-M | PASS | true 5.6/day, estimated 7.5/day (35% off) |
| demand estimate of HD-GRY-L | PASS | true 2.8/day, estimated 3.7/day (33% off) |
| demand estimate of DJ-BLU-M | PASS | true 1.3/day, estimated 1.6/day (20% off) |
| demand estimate of JN-SLM-32 | PASS | true 3.3/day, estimated 3.7/day (11% off) |
| demand estimate of JN-RLX-34 | PASS | true 2.2/day, estimated 2.6/day (17% off) |
| demand estimate of SN-WHT-9 | PASS | true 3.1/day, estimated 3.3/day (6% off) |
| demand estimate of SN-BLK-9 | PASS | true 2.5/day, estimated 1.9/day (22% off) |
| demand estimate of BG-CNV-OS | PASS | true 2.2/day, estimated 1.7/day (24% off) |
| demand estimate of CP-BLK-OS | PASS | true 1.7/day, estimated 1.4/day (16% off) |

## B. Fast mode (5 runs)

| Measure | Score |
|---|---|
| Orders identical to the reference orders | 5/5 |
| AI advice accepted by the checker | 5/5 |
| AI advice accepted on the FIRST try | 5/5 |
| Advice names the most urgent product | 5/5 |
| Average time per run (seconds) | 14.0 |
