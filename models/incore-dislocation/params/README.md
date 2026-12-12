# value_loss_bai2009.csv

Structural damage factor per damage state, as IN-CORE expects it (`incore:valueLossParam`: a Beta distribution on
[lb, ub], fractions of replacement value).

Source: Bai, J.-W., Hueste, M. B. D., and Gardoni, P. (2009). "Probabilistic Assessment of Structural Damage due to
Earthquakes for Buildings in Mid-America." *J. Struct. Eng.* 135(10), 1155–1163,
https://doi.org/10.1061/(ASCE)0733-9445(2009)135:10(1155). Table 9, p. 1158:

| IN-CORE state | Paper state | Range (%) | Mean (%) | Standard deviation (%) |
|---|---|---|---|---|
| DS_0 | Insignificant | 0–1 | 0.50 | 0.2 |
| DS_1 | Moderate | 1–30 | 15.5 | 5.8 |
| DS_2 | Heavy | 30–80 | 55.0 | 10 |
| DS_3 | Complete | 80–100 | 90.0 | 4 |

The paper gives range, mean and standard deviation, not the Beta shape parameters. They are derived by matching
moments on the scaled interval: every mean is the midpoint (m = 0.5) and every standard deviation is 0.2 × range
(s = 0.2), so alpha = beta = m (m (1 − m) / s² − 1) = 2.625 for all four states. `tests/test_dislocation.py` checks
that the file reproduces Table 9.

Caution: these are **earthquake** structural damage factors (ATC-13/ATC-38 data from the 1994 Northridge earthquake),
the share of the structural replacement value needed for repair. Here they only turn "burned" into a value loss of
80–100 % for IN-CORE's dislocation model; a burned-out house's real loss is close to 100 %.
