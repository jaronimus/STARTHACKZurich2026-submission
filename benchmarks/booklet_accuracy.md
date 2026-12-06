# Booklet reader accuracy (12 fictional test booklets)

Reference date 05.12.2026. Made by `python benchmarks/BookletAccuracy.py`. True content: `benchmarks/booklet_truth.py` (read by eye from the photos).

## 1. Reading the entries

| Booklet | Photo | Entries | Correct | To check (right date suggested) | Wrong | Missed | Seconds |
|---|---|---|---|---|---|---|---|
| B1 | B1_Meier_p1-2.jpg | 7 | 3 | 2 (2) | 1 | 1 | 7.4 |
| B1 | B1_Meier_p3-4.jpg | 5 | 3 | 2 (2) | 0 | 0 | 4.9 |
| B1 | B1_Meier_p5-6.jpg | 4 | 3 | 1 (1) | 0 | 0 | 4.5 |
| B2 | B2_Rochat_p1-2.jpg | 3 | 2 | 1 (0) | 0 | 0 | 4.4 |
| B2 | B2_Rochat_p3-4.jpg | 4 | 4 | 0 (0) | 0 | 0 | 4.1 |
| B3 | B3_Zbinden_p1-2.jpg | 3 | 1 | 2 (1) | 0 | 0 | 4.1 |
| B3 | B3_Zbinden_p3-4.jpg | 8 | 4 | 3 (2) | 0 | 1 | 7.1 |
| B3 | B3_Zbinden_p5-6.jpg | 6 | 5 | 1 (1) | 0 | 0 | 5.1 |
| B4 | B4_Furrer_p1-2.jpg | 6 | 0 | 3 (2) | 1 | 2 | 4.9 |
| B4 | B4_Furrer_p3-4.jpg | 9 | 7 | 2 (1) | 0 | 0 | 5.7 |
| B5 | B5_Morand_p1-2.jpg | 6 | 6 | 0 (0) | 0 | 0 | 7.7 |
| B5 | B5_Morand_p3-4.jpg | 7 | 7 | 0 (0) | 0 | 0 | 6.2 |
| B7 | B7_Bernasconi_p1-2.jpg | 3 | 2 | 0 (0) | 0 | 1 | 4.7 |
| B7 | B7_Bernasconi_p3-4.jpg | 9 | 9 | 0 (0) | 0 | 0 | 7.9 |
| B8 | B8_Dufour_p1.jpg | 3 | 3 | 0 (0) | 0 | 0 | 5.8 |
| B8 | B8_Dufour_p2.jpg | 8 | 4 | 2 (2) | 0 | 2 | 8.3 |
| B9 | B9_Wicki_p1-2.jpg | 7 | 4 | 2 (2) | 1 | 0 | 7.5 |
| B9 | B9_Wicki_p3-4.jpg | 4 | 2 | 2 (2) | 0 | 0 | 6.0 |
| B9 | B9_Wicki_p5-6.jpg | 6 | 6 | 0 (0) | 0 | 0 | 6.5 |
| B10 | B10_Rueegg_p1.jpg | 3 | 1 | 0 (0) | 0 | 2 | 11.9 |
| B10 | B10_Rueegg_p2.jpg | 7 | 1 | 5 (2) | 0 | 1 | 11.9 |
| B11 | B11_Gysin_p1-2.jpg | 3 | 0 | 3 (1) | 0 | 0 | 7.0 |
| B11 | B11_Gysin_p3-4.jpg | 13 | 5 | 6 (6) | 0 | 2 | 11.7 |
| B11 | B11_Gysin_p5-6.jpg | 5 | 3 | 2 (2) | 0 | 0 | 6.0 |
| R1 | R1_Bruegger_p1.jpg | 11 | 9 | 2 (2) | 0 | 0 | 15.0 |
| R1 | R1_Bruegger_p2.jpg | 11 | 11 | 0 (0) | 0 | 0 | 16.4 |
| R2 | R2_Aebischer_p1.jpg | 11 | 10 | 1 (1) | 0 | 0 | 14.6 |
| R2 | R2_Aebischer_p2.jpg | 12 | 7 | 4 (4) | 0 | 1 | 15.0 |
| **All** | | 184 | 122 | 46 (36) | 3 | 13 | 222.1 |

Wrong or missed entries:

- B1 B1_Meier_p1-2.jpg: 1993-11-05 Diphtheria-tetanus-pertussis-polio (dTpa-IPV): missed
- B1 B1_Meier_p1-2.jpg: 1997-09-12 Diphtheria-tetanus-pertussis-polio (dTpa-IPV): wrong (read 1997-09-12 Diphtheria-tetanus (dT))
- B3 B3_Zbinden_p3-4.jpg: 2025-10-21 Influenza: missed
- B4 B4_Furrer_p1-2.jpg: 1981-04-03 Diphtheria-tetanus-pertussis-polio (dTpa-IPV): wrong (read 1981-04-03 Diphtheria-tetanus (dT))
- B4 B4_Furrer_p1-2.jpg: 1981-08-10 Diphtheria-tetanus-pertussis-polio (dTpa-IPV): missed
- B4 B4_Furrer_p1-2.jpg: 2006-09-14 Diphtheria-tetanus-pertussis-polio (dTpa-IPV): missed
- B7 B7_Bernasconi_p1-2.jpg: year only Diphtheria-tetanus (dT): missed
- B8 B8_Dufour_p2.jpg: 2016-03-21 TBE (FSME): missed
- B8 B8_Dufour_p2.jpg: 2024-11-05 COVID-19: missed
- B9 B9_Wicki_p1-2.jpg: 1993-03-11 Diphtheria-tetanus-pertussis-polio (dTpa-IPV): wrong (read 1993-03-11 Diphtheria-tetanus-polio (dT-IPV))
- B10 B10_Rueegg_p1.jpg: year only Diphtheria-tetanus-polio (dT-IPV): missed
- B10 B10_Rueegg_p1.jpg: 1999-06-14 Diphtheria-tetanus (dT): missed
- B10 B10_Rueegg_p2.jpg: 2025-10-27 COVID-19: missed
- B11 B11_Gysin_p3-4.jpg: 2010-11-18 Pneumococcal: missed
- B11 B11_Gysin_p3-4.jpg: 2016-10-15 Pneumococcal: missed
- R2 R2_Aebischer_p2.jpg: 1976-01-04 other vaccine: missed

## 2. Status per vaccine

Same status and next date as with the true record. 'Reader only': accepted entries, nothing confirmed. 'After confirmation': the pharmacist filled in the entries shown as unclear.

| Booklet | Vaccines | Reader only | After confirmation |
|---|---|---|---|
| B1 Meier (ZH) | 11 | 8 | 10 |
| B2 Rochat (NE) | 11 | 10 | 11 |
| B3 Zbinden (BE) | 11 | 9 | 11 |
| B4 Furrer (VS) | 11 | 9 | 11 |
| B5 Morand (VD) | 11 | 11 | 11 |
| B7 Bernasconi (TI) | 11 | 10 | 11 |
| B8 Dufour (GE) | 11 | 9 | 11 |
| B9 Wicki (LU) | 11 | 9 | 11 |
| B10 Rüegg (SG) | 11 | 6 | 11 |
| B11 Gysin-Meyer (BS) | 11 | 8 | 11 |
| R1 Brügger (BE) | 11 | 10 | 11 |
| R2 Aebischer (ZH) | 11 | 11 | 11 |
| **All** | 132 | 110 | 131 |

### Status from the true record

| Booklet | Vaccine | Status | Next dose |
|---|---|---|---|
| B1 | COVID-19 | UP_TO_DATE | |
| B1 | Diphtheria-tetanus | UP_TO_DATE | 22.05.2037 |
| B1 | Pertussis | UP_TO_DATE | |
| B1 | Poliomyelitis | UP_TO_DATE | |
| B1 | Herpes zoster (shingles) | UP_TO_DATE | |
| B1 | Influenza | UP_TO_DATE | |
| B1 | Meningococci A, C, W, Y | UP_TO_DATE | |
| B1 | Meningococci B | UP_TO_DATE | |
| B1 | Pneumococcal | UP_TO_DATE | |
| B1 | RSV | UP_TO_DATE | |
| B1 | TBE (FSME) | BOOSTER_DUE | 19.11.2026 |
| B2 | COVID-19 | BOOSTER_DUE | 15.10.2026 |
| B2 | Diphtheria-tetanus | INFO_MISSING | |
| B2 | Pertussis | UP_TO_DATE | |
| B2 | Poliomyelitis | CATCH_UP_NEEDED | 05.12.2026 |
| B2 | Herpes zoster (shingles) | UP_TO_DATE | 15.12.2026 |
| B2 | Influenza | BOOSTER_DUE | 15.10.2026 |
| B2 | Meningococci A, C, W, Y | UP_TO_DATE | |
| B2 | Meningococci B | UP_TO_DATE | |
| B2 | Pneumococcal | CATCH_UP_NEEDED | 05.12.2026 |
| B2 | RSV | UP_TO_DATE | |
| B2 | TBE (FSME) | CATCH_UP_NEEDED | 05.12.2026 |
| B3 | COVID-19 | BOOSTER_DUE | 15.10.2026 |
| B3 | Diphtheria-tetanus | INFO_MISSING | |
| B3 | Pertussis | UP_TO_DATE | |
| B3 | Poliomyelitis | CATCH_UP_NEEDED | 05.12.2026 |
| B3 | Herpes zoster (shingles) | UP_TO_DATE | |
| B3 | Influenza | BOOSTER_DUE | 15.10.2026 |
| B3 | Meningococci A, C, W, Y | UP_TO_DATE | |
| B3 | Meningococci B | UP_TO_DATE | |
| B3 | Pneumococcal | CATCH_UP_NEEDED | 09.10.2014 |
| B3 | RSV | CATCH_UP_NEEDED | 05.12.2026 |
| B3 | TBE (FSME) | BOOSTER_DUE | 20.05.2018 |
| B4 | COVID-19 | UP_TO_DATE | |
| B4 | Diphtheria-tetanus | INFO_MISSING | |
| B4 | Pertussis | UP_TO_DATE | |
| B4 | Poliomyelitis | UP_TO_DATE | |
| B4 | Herpes zoster (shingles) | UP_TO_DATE | |
| B4 | Influenza | UP_TO_DATE | |
| B4 | Meningococci A, C, W, Y | UP_TO_DATE | |
| B4 | Meningococci B | UP_TO_DATE | |
| B4 | Pneumococcal | UP_TO_DATE | |
| B4 | RSV | UP_TO_DATE | |
| B4 | TBE (FSME) | CATCH_UP_NEEDED | 04.10.2020 |
| B5 | COVID-19 | UP_TO_DATE | |
| B5 | Diphtheria-tetanus | UP_TO_DATE | 04.06.2029 |
| B5 | Pertussis | UP_TO_DATE | |
| B5 | Poliomyelitis | UP_TO_DATE | |
| B5 | Herpes zoster (shingles) | UP_TO_DATE | |
| B5 | Influenza | UP_TO_DATE | |
| B5 | Meningococci A, C, W, Y | UP_TO_DATE | |
| B5 | Meningococci B | CATCH_UP_NEEDED | 12.10.2026 |
| B5 | Pneumococcal | UP_TO_DATE | |
| B5 | RSV | UP_TO_DATE | |
| B5 | TBE (FSME) | CATCH_UP_NEEDED | 05.12.2026 |
| B7 | COVID-19 | BOOSTER_DUE | 15.10.2026 |
| B7 | Diphtheria-tetanus | INFO_MISSING | |
| B7 | Pertussis | UP_TO_DATE | |
| B7 | Poliomyelitis | CATCH_UP_NEEDED | 05.12.2026 |
| B7 | Herpes zoster (shingles) | UP_TO_DATE | |
| B7 | Influenza | BOOSTER_DUE | 15.10.2026 |
| B7 | Meningococci A, C, W, Y | UP_TO_DATE | |
| B7 | Meningococci B | UP_TO_DATE | |
| B7 | Pneumococcal | CATCH_UP_NEEDED | 05.12.2026 |
| B7 | RSV | CATCH_UP_NEEDED | 05.12.2026 |
| B7 | TBE (FSME) | UP_TO_DATE | |
| B8 | COVID-19 | BOOSTER_DUE | 15.10.2026 |
| B8 | Diphtheria-tetanus | CATCH_UP_NEEDED | 05.12.2026 |
| B8 | Pertussis | UP_TO_DATE | |
| B8 | Poliomyelitis | CATCH_UP_NEEDED | 05.12.2026 |
| B8 | Herpes zoster (shingles) | UP_TO_DATE | |
| B8 | Influenza | BOOSTER_DUE | 15.10.2026 |
| B8 | Meningococci A, C, W, Y | UP_TO_DATE | |
| B8 | Meningococci B | UP_TO_DATE | |
| B8 | Pneumococcal | UP_TO_DATE | |
| B8 | RSV | UP_TO_DATE | |
| B8 | TBE (FSME) | BOOSTER_DUE | 21.03.2026 |
| B9 | COVID-19 | UP_TO_DATE | |
| B9 | Diphtheria-tetanus | UP_TO_DATE | 14.06.2043 |
| B9 | Pertussis | UP_TO_DATE | |
| B9 | Poliomyelitis | UP_TO_DATE | |
| B9 | Herpes zoster (shingles) | UP_TO_DATE | |
| B9 | Influenza | UP_TO_DATE | |
| B9 | Meningococci A, C, W, Y | UP_TO_DATE | |
| B9 | Meningococci B | UP_TO_DATE | |
| B9 | Pneumococcal | UP_TO_DATE | |
| B9 | RSV | UP_TO_DATE | |
| B9 | TBE (FSME) | UP_TO_DATE | 21.03.2027 |
| B10 | COVID-19 | BOOSTER_DUE | 15.10.2026 |
| B10 | Diphtheria-tetanus | INFO_MISSING | |
| B10 | Pertussis | UP_TO_DATE | |
| B10 | Poliomyelitis | INFO_MISSING | |
| B10 | Herpes zoster (shingles) | CATCH_UP_NEEDED | 05.12.2026 |
| B10 | Influenza | BOOSTER_DUE | 15.10.2026 |
| B10 | Meningococci A, C, W, Y | UP_TO_DATE | |
| B10 | Meningococci B | UP_TO_DATE | |
| B10 | Pneumococcal | CATCH_UP_NEEDED | 05.12.2026 |
| B10 | RSV | UP_TO_DATE | |
| B10 | TBE (FSME) | UP_TO_DATE | 22.04.2031 |
| B11 | COVID-19 | BOOSTER_DUE | 15.10.2026 |
| B11 | Diphtheria-tetanus | INFO_MISSING | |
| B11 | Pertussis | UP_TO_DATE | |
| B11 | Poliomyelitis | CATCH_UP_NEEDED | 05.12.2026 |
| B11 | Herpes zoster (shingles) | UP_TO_DATE | |
| B11 | Influenza | BOOSTER_DUE | 15.10.2026 |
| B11 | Meningococci A, C, W, Y | UP_TO_DATE | |
| B11 | Meningococci B | UP_TO_DATE | |
| B11 | Pneumococcal | BOOSTER_DUE | 15.10.2017 |
| B11 | RSV | UP_TO_DATE | |
| B11 | TBE (FSME) | CATCH_UP_NEEDED | 05.12.2026 |
| R1 | COVID-19 | UP_TO_DATE | |
| R1 | Diphtheria-tetanus | UP_TO_DATE | 14.05.2041 |
| R1 | Pertussis | UP_TO_DATE | |
| R1 | Poliomyelitis | UP_TO_DATE | |
| R1 | Herpes zoster (shingles) | UP_TO_DATE | |
| R1 | Influenza | UP_TO_DATE | |
| R1 | Meningococci A, C, W, Y | UP_TO_DATE | |
| R1 | Meningococci B | UP_TO_DATE | |
| R1 | Pneumococcal | UP_TO_DATE | |
| R1 | RSV | UP_TO_DATE | |
| R1 | TBE (FSME) | CATCH_UP_NEEDED | 01.02.2012 |
| R2 | COVID-19 | UP_TO_DATE | |
| R2 | Diphtheria-tetanus | BOOSTER_DUE | 22.08.2020 |
| R2 | Pertussis | UP_TO_DATE | |
| R2 | Poliomyelitis | UP_TO_DATE | |
| R2 | Herpes zoster (shingles) | UP_TO_DATE | |
| R2 | Influenza | UP_TO_DATE | |
| R2 | Meningococci A, C, W, Y | UP_TO_DATE | |
| R2 | Meningococci B | UP_TO_DATE | |
| R2 | Pneumococcal | UP_TO_DATE | |
| R2 | RSV | UP_TO_DATE | |
| R2 | TBE (FSME) | UP_TO_DATE | 03.05.2027 |
