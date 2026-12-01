# RSI-R-3.0-Core — Sprint 1 / persistencia intergeneracional

Esta edición añade persistencia **entre generaciones** al ejecutor `R-2.2-F` sin cambiar el núcleo cognitivo ni la matriz experimental. Leer primero `INFORME_CHECKPOINTS.md`.

## Instalación y verificación

Linux/POSIX, Python 3 con módulos estándar (`sqlite3`, `fcntl`, `gzip`). Las pruebas se ejecutaron con CPython 3.13.5. Para continuar un diario existente, se exige la misma versión exacta de Python y los mismos hashes de fuente, configuración y calibración. No usar `python -O`. Extraer en una carpeta nueva sobre un sistema de archivos local; no usar el runner antiguo simultáneamente.

```bash
sha256sum -c SHA256SUMS_CHECKPOINTS.txt
python3 -B diagnostics/verify_checkpoint_release.py
python3 -B diagnostics/test_checkpoints.py
python3 -B diagnostics/test_checkpoint_library.py
python3 -B diagnostics/test_F0.py
python3 -B diagnostics/test_F1_fast.py
```

La comprobación histórica usa el runner original conservado en `provenance/` (no ejecutar ese archivo). No utilizar directamente el manifiesto antiguo sobre el runner nuevo: se obtendrá la discrepancia esperada del único fuente sustituido. El nuevo manifiesto cubre el entregable completo.

## Reanudación del Sprint 1 (no iniciada en esta edición)

Estado de partida: 44/80 campañas; las 16 semillas `F_bridge` 60336–60351 siguen pendientes, y las 20 de `F_bridge_stitch` también. Los 38 controles históricos reutilizados siguen referenciados. No activar Stitch hasta el dictamen de la primera etapa. Los dos replays de ingeniería sobre semillas ya completas no son nuevos miembros de la población.

Para un lote persistente, sin restricciones temporales de sesión:

```bash
python3 -B run_capped_population.py \
  --out results_F_capped --variants F_bridge \
  --seeds $(seq 60336 60351) --allow-partial-development --workers 4
```

En un entorno de ventanas cortas, limitar **cada invocación por semilla** (no la campaña total):

```bash
python3 -B run_capped_population.py \
  --out results_F_capped --variants F_bridge \
  --seeds 60336 60337 60338 60339 --allow-partial-development \
  --workers 4 --max-generations-per-job 1
```

Repetir con las mismas semillas para continuar. Omitir `--max-generations-per-job` para ejecución continua. La opción no es un límite de segundos; una generación puede durar más que la ventana. Si se mata un proceso, la generación no comprometida se repite; las anteriores se conservan. Se distingue `checkpointed:n/20`, `complete` y `cached`. Un `complete_with_blocking_commit_failure` no habilita Gate 1.

```bash
python3 -B diagnostics/checkpoint_status.py --input results_F_capped
```

`checkpoint.sqlite3` se almacena bajo `results_F_capped/<brazo>/<semilla>/`. Durante una escritura puede existir `checkpoint.sqlite3-journal`; no copiar un diario activo ni eliminar su rollback journal. Para migrar, detener escritores, abrir/recover con el mismo ejecutor o copiar el conjunto de ficheros detenido, y verificar antes de reanudar. Cuando se publican ambos ficheros finales (`campaign.json.gz`, `summary.json`), el checkpoint se elimina. No borrar el archivo `.checkpoint.lock` mientras otro proceso pueda usarlo. El estado operativo no es un resultado de Gate 1.

La matriz se agrega con los scripts originales. Para controles reutilizados se requiere el ZIP anterior `RSI_R_3_0_Core_Fase_1_AH_20x20_COMPLETO.zip`, extraído por separado; `$AH` es su raíz. No contiene datos nuevos y no es necesario para ejecutar `F_bridge`.

```bash
python3 -B diagnostics/report_capped.py --input results_F_capped \
  --source "$AH/results_AH_metered" --out analysis_F --verify-records
python3 -B diagnostics/analyze_capped.py --input results_F_capped --out analysis_F
```

La segunda etapa (`F_bridge_stitch`) queda sujeta al criterio preestablecido: `F_bridge` completo, transferencia G20 ≥83/120, U de transferencia ≤11.239.388.593, revisión de val_bridge y ausencia de regresiones o fallos bloqueantes. La auditoría fría y el cierre formal se realizarán durante el cierre del Sprint 1, no se confunden con estas pruebas de ingeniería. En caso de fallo detener antes de Stitch; `F_dom` sigue diferido.

## Reproducciones de ingeniería

```bash
python3 -B diagnostics/replay_checkpoints.py F_bridge 60335 1 --out /tmp/replay_g1.json
python3 -B diagnostics/replay_checkpoints.py F_bridge 60332 19 --out /tmp/replay_g19.json
python3 -B diagnostics/benchmark_checkpoint_io.py 60332 --out /tmp/io.json
python3 -B diagnostics/replay_full_campaign.py 60335 --scratch /tmp/checkpoint-replay --report /tmp/replay_60335.json --slice 5
```

El último comando usa semillas ya completas en una carpeta de validación distinta. Nunca debe apuntar a `results_F_capped`. Consultar `validation_checkpoints/` para pruebas y resultados reales de esta edición.
