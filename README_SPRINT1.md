# RSI-R-2.2-F / Sprint 1

Código experimental de las tres compuertas y ejecutor con cuotas. El estado real de la matriz y Gate 1 figura en `INFORME_SPRINT1.md` y `analysis_F/status.json`. No confundir los controles reutilizados, los replays de estados y los ensayos mecánicos con nuevas campañas poblacionales.

## Reproducción

Extraer este paquete en una carpeta nueva. Para reutilizar las 38 campañas no truncadas, extraer por separado `RSI_R_3_0_Core_Fase_1_AH_20x20_COMPLETO.zip`; sustituir `$AH` por el directorio que contiene `results_AH_metered`. No se necesita copiar los grandes JSON históricos dentro de este paquete.

```bash
sha256sum -c SHA256SUMS_SPRINT1.txt
python3 -B -m unittest discover -s rsi_r_2/tests
python3 -B diagnostics/test_F0.py
python3 -B diagnostics/test_F1_fast.py
python3 -B diagnostics/verify_reuse.py --source "$AH/results_AH_metered" --out results/reuse_manifest.json
python3 -B run_capped_population.py --out results_F_capped --variants A_capped H_capped F_bridge F_bridge_stitch --workers 4 --reuse-manifest results/reuse_manifest.json --source "$AH/results_AH_metered" --plan-only
# Solo tras validar las pruebas y el plan, quitar --plan-only:
python3 -B run_capped_population.py --out results_F_capped --variants A_capped H_capped F_bridge F_bridge_stitch --workers 4 --reuse-manifest results/reuse_manifest.json --source "$AH/results_AH_metered"
python3 -B diagnostics/report_capped.py --input results_F_capped --source "$AH/results_AH_metered" --out analysis_F --verify-records
python3 -B diagnostics/audit_capped.py results_F_capped/F_bridge/60332/campaign.json.gz
```

El ejecutor solo admite semillas 60332–60351 y guarda atómicamente cada campaña completa. `--allow-partial-development` existe para reanudar subconjuntos de diagnóstico y no autoriza tratarlos como poblaciones completas. Los controles reutilizados se referencian por hash. Los nuevos linajes usan el esquema `RSI-R-2.2-F-capped-v1`, que distingue las transiciones nulas explícitas de las generaciones con un `GenerationResult` completo. Una transición con `commit_failure` es bloqueante para Gate 1, incluso si conserva el estado y respeta los techos.

El runner original `run_metered_population.py` permanece como referencia histórica, no se usa para los nuevos brazos F. `F_dom` se ha pospuesto de acuerdo con v2.1. No se recalibra U.
