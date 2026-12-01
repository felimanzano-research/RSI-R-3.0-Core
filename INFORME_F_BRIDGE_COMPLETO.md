# RSI-R-3.0-Core — Sprint 1: cierre del brazo F_bridge

**Fecha:** 30-11-2026 (UTC del contenedor). **Estado:** F_bridge 20/20 completo; NO-GO del bloque por coste de transferencia. Gate 1 formal no superado y matriz deliberadamente incompleta (Stitch no lanzado).

## 1. Resumen ejecutivo

Se ejecutaron las 16 campañas nuevas 60336–60351 con 20 transiciones cada una, sin alterar los fuentes cognitivos ni las tarifas U, ni reejecutar las cuatro campañas F ya completas. El brazo termina con 86/120 resueltas en transferencia (A=84, H=85), pero 13.103.704.104 U, +22,42 % frente a A. El límite es 11.239.388.593 U; el exceso absoluto es 1.864.315.511 U (16,59 % sobre el techo). El criterio de cobertura se cumple y el de coste falla. No se abre Sprint 2 ni se ejecutan las 20 campañas Stitch.

El puente no es inerte: hay 7 rechazos registrados de 77 comparaciones, 6 de ellos en propuestas que cambian prune. Sin embargo, el coste final de transferencia solo mejora un 1,20 % respecto de H; 15/20 semillas tienen exactamente el mismo U de transferencia que H. El paquete Pareto+puente no ha neutralizado la inversión de escala. No puede atribuirse causalmente el resultado a un componente aislado.

## 2. Protocolo congelado y ejecución real

- Base: entregable `RSI_R_3_0_Core_Sprint1_Checkpoints_COMPLETO.zip`; fuente `POPULATION_SOURCE_SHA256_CHECKPOINTS.txt`, manifiesto `SHA256SUMS_CHECKPOINTS.txt`. Los 204 hashes originales se comprobaron antes y después sin discrepancias.
- Configuración: `slots_e1`, selección `batch`, `pareto_u`, `use_val_bridge=True`, `use_stitch=False`, `transactional=True`; `bank_size=6`, `width=3`, `task_budget=500`, `transfer_budget=900`, `mutation_depth=1`, `meta_limit=24`.
- U congelada: F0-events-v3, `U = 576*vm_steps + 373*obs_ops + 635*qf_lia_ops`. Cuota 6.500.000.000 U por generación y 72.000.000.000 U por campaña. Se conserva la reserva transaccional preexistente.
- Solo semillas 60336–60351; no F_dom, Stitch, semillas piloto ni confirmatorias. Cuatro trabajadores, cuota efectiva de cuatro CPU, 4 GiB de memoria cgroup.
- Plan-only confirmó exactamente 16 trabajos. Se ejecutó el siguiente comando desde la raíz del entregable:

```bash
python3 -u -B run_capped_population.py --out results_F_capped \
  --variants F_bridge --seeds $(seq 60336 60351) \
  --allow-partial-development --workers 4
```

Inicio del proceso registrado aproximadamente 22:19:35 UTC; última publicación 22:34:34 UTC (aprox. 899 s de reloj). Suma de CPU registrada en las 16 campañas: 2998.306 s. Esta telemetría no es U. La corrida finalizó con 16 entradas `complete` en el log; no se capturó un código de salida explícito del proceso detached, pero se constató ausencia de procesos activos y existencia de todos los archivos finales verificados. No se produjo reinicio real en este lote; sí se utilizaron los diarios SQLite en cada generación y se observó su publicación y retirada al completar las campañas. La equivalencia de reanudación procede de la validación anterior, no de una nueva ablación de checkpoints.

## 3. Cobertura de la matriz

| Brazo | Históricas/reutilizadas antes de esta corrida | Nuevas en esta corrida | Completas | Pendientes |
|---|---:|---:|---:|---:|
| A_capped | 20 | 0 | 20 | 0 |
| H_capped | 20 | 0 | 20 | 0 |
| F_bridge | 4 | 16 | 20 | 0 |
| F_bridge_stitch | 0 | 0 | 0 | 20 |
| Total | 44 | 16 | 60 | 20 |

De las 44 anteriores, 38 eran controles históricos reutilizados y 6 campañas nuevas del Sprint 1 previo. No se contabilizan como campañas poblacionales los replays de ingeniería.

## 4. Resultados agregados en G20

| Métrica (20 semillas) | A_capped | H_capped | F_bridge | F vs A |
|---|---:|---:|---:|---:|
| Held resueltas /120 | 8 | 7 | 7 | -1 |
| Transfer resueltas /120 | 84 | 85 | 86 | +2 |
| Held U | 2.624.882.947 | 2.203.890.015 | 2.177.467.560 | -17,05 % |
| Transfer U | 10.704.179.613 | 13.262.447.963 | 13.103.704.104 | 22,42 % |
| Aprendizaje acumulado U | 1.001.859.813.577 | 1.304.487.894.158 | 1.372.269.348.656 | 36,97 % |

H presenta +23,90 % en U de transferencia respecto de A; F conserva +22,42 %. La mediana de la razón pareada F/A es 1,1689057337 (+16,89 %); frente a H es 1,0. F reduce U de held un 17,05 % respecto a A, pero pierde una tarea held. La diferencia de aprendizaje F/H es +5,20 %.

| Comparación pareada G20 | Menor U | Igual U | Mayor U | Más resueltas | Igual | Menos |
|---|---:|---:|---:|---:|---:|---:|
| F vs A_capped | 4 | 3 | 13 | 3 | 16 | 1 |
| F vs H_capped | 3 | 15 | 2 | 1 | 19 | 0 |

Estas comparaciones descriptivas son pareadas por semilla. No se afirma significación estadística ni una prueba formal de no-inferioridad inferencial: Gate 1 utiliza los umbrales deterministas preestablecidos. Las referencias A/H proceden de `analysis_F/seeds.csv`, incluido en el manifiesto original y nuevamente verificado. Los archivos brutos de las 38 campañas A/H reutilizadas se encuentran en el entregable AH anterior, no se han vuelto a auditar aquí.

## 5. Resultados por semilla

| Semilla | Origen | F res. /6 | A res. | H res. | F transfer U | A transfer U | H transfer U | F aprendizaje U | Puente evaluados/rechazados | prune evaluados/rechazados |
|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 60332 | anterior | 4 | 4 | 4 | 256.986.840 | 315.043.740 | 256.986.840 | 71.922.318.297 | 5/0 | 4/0 |
| 60333 | anterior | 4 | 3 | 4 | 799.253.639 | 933.314.109 | 799.253.639 | 68.645.020.188 | 2/0 | 1/0 |
| 60334 | anterior | 2 | 2 | 2 | 296.988.643 | 296.988.643 | 296.988.643 | 69.683.506.524 | 4/0 | 3/0 |
| 60335 | anterior | 4 | 4 | 4 | 395.526.136 | 395.526.136 | 395.526.136 | 69.885.834.610 | 3/0 | 2/0 |
| 60336 | nueva | 5 | 4 | 4 | 649.900.876 | 775.355.352 | 672.450.371 | 57.447.773.312 | 4/0 | 3/0 |
| 60337 | nueva | 4 | 4 | 4 | 513.817.843 | 329.046.480 | 513.817.843 | 67.313.947.659 | 2/0 | 1/0 |
| 60338 | nueva | 3 | 3 | 3 | 463.751.418 | 310.385.239 | 463.751.418 | 59.551.830.253 | 4/0 | 3/0 |
| 60339 | nueva | 5 | 5 | 5 | 831.706.720 | 461.970.599 | 831.706.720 | 69.462.337.233 | 2/0 | 1/0 |
| 60340 | nueva | 5 | 5 | 5 | 623.234.346 | 429.351.362 | 623.234.346 | 62.822.488.678 | 4/2 | 2/1 |
| 60341 | nueva | 2 | 2 | 2 | 602.395.706 | 408.568.484 | 602.395.706 | 71.363.098.540 | 5/0 | 4/0 |
| 60342 | nueva | 4 | 4 | 4 | 556.498.896 | 516.938.085 | 394.044.194 | 71.811.745.469 | 3/0 | 1/0 |
| 60343 | nueva | 5 | 5 | 5 | 620.449.251 | 620.449.251 | 1.063.896.561 | 68.159.677.005 | 7/3 | 5/3 |
| 60344 | nueva | 5 | 5 | 5 | 883.929.501 | 436.387.243 | 883.929.501 | 64.545.251.209 | 5/0 | 4/0 |
| 60345 | nueva | 5 | 5 | 5 | 791.122.520 | 699.950.122 | 791.122.520 | 70.984.569.490 | 3/0 | 2/0 |
| 60346 | nueva | 5 | 5 | 5 | 913.188.097 | 873.299.337 | 913.188.097 | 71.758.623.270 | 5/0 | 4/0 |
| 60347 | nueva | 5 | 5 | 5 | 444.272.423 | 288.532.483 | 288.532.483 | 71.758.534.159 | 4/2 | 3/2 |
| 60348 | nueva | 6 | 6 | 6 | 1.050.680.887 | 637.268.388 | 1.050.680.887 | 71.780.822.545 | 5/0 | 4/0 |
| 60349 | nueva | 4 | 3 | 4 | 756.321.619 | 888.407.369 | 767.263.315 | 71.758.577.797 | 2/0 | 1/0 |
| 60350 | nueva | 4 | 4 | 4 | 719.282.339 | 595.651.379 | 719.282.339 | 71.908.056.396 | 4/0 | 3/0 |
| 60351 | nueva | 5 | 6 | 5 | 934.396.404 | 491.745.812 | 934.396.404 | 69.705.336.022 | 4/0 | 3/0 |

Subconjunto nuevo: 72/96 tareas en transferencia, 11.354.948.846 U de transferencia y 1.092.132.669.037 U de aprendizaje. Las cuatro previas aportan 14/24 y 1.748.755.258 U. El umbral es poblacional (20 semillas), no se aplica aislado a los 16 nuevos linajes.

## 6. Diagnóstico de val_bridge y prune

| Indicador | 4 previas | 16 nuevas | 20 totales |
|---|---:|---:|---:|
| Comparaciones registradas | 14 | 63 | 77 |
| Aceptadas por puente | 14 | 56 | 70 |
| Rechazadas por puente | 0 | 7 | 7 |
| Aceptadas con cambio prune | 10 | 38 | 48 |
| Rechazadas con cambio prune | 0 | 6 | 6 |
| U observable del puente | 26.816.295.570 | 111.454.398.022 | 138.270.693.592 |

Tasa de rechazo: 7/77 = 9,09 %; en las nuevas 7/63 = 11,11 %. En cambios prune, 6/54 = 11,11 % (6/44 = 13,64 % en las nuevas). Son eventos registrados, no necesariamente políticas únicas: una política puede reaparecer en distintas generaciones. El puente solo evalúa candidatos que superaron compuertas previas, y truncamientos pueden impedir registrar una evaluación incompleta. No se puede interpretar 7/2937 como sensibilidad del puente.

### 6.1 Rechazos concretos

| Semilla/G | Slots | Expresión prune | Res. cand/ref | U cand/ref | Exp. cand/ref | Diferidos cand/ref |
|---|---|---|---:|---:|---:|---:|
| 60340/G2 | queue | `0` | 5/6 | 968.127.525/593.710.489 | 2558/1588 | 0/0 |
| 60340/G2 | queue, prune | `["v","cost"]` | 5/6 | 958.253.733/593.710.489 | 2558/1588 | 2857/0 |
| 60343/G3 | prune | `["call","p_ifpos",["v","matched"],["v","refuted"],["v","cost"]]` | 5/5 | 922.294.904/836.748.332 | 2179/1987 | 1724/0 |
| 60343/G5 | prune | `["call","p_ifpos",["v","matched"],["v","refuted"],["v","cost"]]` | 5/5 | 922.294.904/836.748.332 | 2179/1987 | 1724/0 |
| 60343/G6 | prune | `["call","p_sub",["v","nodes"],["v","matched"]]` | 5/5 | 939.317.432/836.748.332 | 2179/1987 | 1724/0 |
| 60347/G6 | prune | `["call","p_sub",["v","nodes"],["v","matched"]]` | 5/5 | 1.015.466.623/881.170.100 | 2316/2111 | 2318/2394 |
| 60347/G12 | prune | `["call","p_sub",["v","nodes"],["v","matched"]]` | 5/5 | 1.015.466.623/881.170.100 | 2316/2111 | 2318/2394 |

El puente veta efectivamente ambos atractores sintácticos de interés (`p_ifpos` y `p_sub`) en contextos concretos; no procede una lista negra sintáctica. De los siete rechazos, dos presentan pérdida de cobertura y cinco igual cobertura pero mayor U y expansiones. Los dos eventos de 60343 G3/G5 y los de 60347 G6/G12 son repeticiones observacionales en su contexto.

### 6.2 Lo que el puente deja pasar

La regla existente para una política objeto es `cc >= rc and (cc > rc or (cu <= ru and ce <= re))`, donde cc/rc son coberturas y cu/ru, ce/re los costes y expansiones. De las 70 comparaciones aprobadas, 34 tienen ganancia de cobertura, ninguna aumenta U y una aumenta expansiones. De las 48 aprobadas que modifican prune, 12 ganan cobertura y 40 aumentan el número total de diferimientos en el banco puente. De las 29 propuestas prune seleccionadas, 21 aumentan diferimientos. En total hay 49 candidatos seleccionados entre los que pasan el puente.

Esta observación descarta una explicación simplista: aunque la regla permite en principio pagar más U si mejora la cobertura, **ningún candidato que pasó el puente en esta muestra lo hizo con mayor U observado**. El problema no queda resuelto simplemente eliminando esa disyunción de coste. La evidencia es compatible con validación demasiado localizada, selección de políticas que mejoran en bancos de seis tareas pero no generalizan al banco fijo de transferencia, o acumulación de cambios que alteran el incumbente. El puente compara al incumbente local, no directamente a A. No se ha aislado causalmente la contribución de cada mecanismo. Los aumentos de diferimientos tampoco demuestran por sí solos que todos sean tempranos o perjudiciales; esa inferencia requiere inspección de trazas y criterio semántico.

### 6.3 Filtrado previo y coste

En los registros completos constan 2.937 candidatos evaluados, de los que 575 modifican prune. De estos, 54 tienen comparación de puente. La distribución registrada por motivo para las propuestas prune es:

| Motivo | Eventos |
|---|---:|
| `dev_rejected:coverage_regression` | 351 |
| `dev_rejected:occam_gate_bloat` | 100 |
| `val_accepted:effort_gain` | 48 |
| `dev_rejected:insufficient_gain` | 48 |
| `val_rejected:insufficient_gain` | 7 |
| `dev_rejected:effort_cost_regression` | 6 |
| `bridge_rejected:non_regression` | 6 |
| `dev_rejected:compression_cost_regression` | 4 |
| `val_rejected:effort_cost_regression` | 3 |
| `val_rejected:occam_gate_bloat` | 2 |

El U observable del puente (candidatos más referencia una vez por generación cuando existe comparación registrada) suma 138.270.693.592 U, 10,08 % del aprendizaje F. Es una reconstrucción de comparaciones registradas, no necesariamente el coste total de intentos incompletos; no se añade de nuevo al presupuesto.

## 7. Presupuesto, promociones y transiciones

| Estado | 16 nuevas | 20 totales |
|---|---:|---:|
| `completed` | 286 | 361 |
| `truncated_completed` | 26 | 30 |
| `truncated_before_commit` | 2 | 3 |
| `campaign_exhausted` | 6 | 6 |
| `commit_failure` | 0 | 0 |

400 transiciones registradas; 391 contienen un registro de generación, 9 son nulas explícitas. En el bloque nuevo: 320 transiciones, 312 con registro, 8 nulas. No se inventan métricas dev/val para las nulas. Máximo U por generación: 6.258.205.941; máximo U por campaña: 71.922.318.297 (nuevas: 71.908.056.396). Los 400 registros respetan ambos techos. 33 denegaciones contabilizadas; 0 fallos de cierre.

Promociones: 49 objeto, 24 meta, 0 conjuntas. Cero promociones seleccionadas con regresión de coste por compresión en dev/val, según el verificador de registros. Una semilla (60341) presenta caída pico→G20 en transferencia: 3→2, 1/20 (5 %). No hay admisión de primitivas por Stitch: brazo deshabilitado.

## 8. Integridad, reproducibilidad y alcance de auditoría

- `verify_campaign` ejecutado sobre los 20 archivos de F_bridge completos, con verificación de SHA-256 del archivo contra el resumen y digest semántico, configuración exacta, identidad de estado y encadenamiento de transiciones, linealidad de U, cuotas, cierre, identidades de política y consistencia de los registros. No hubo discrepancias.
- Verificación de los 204 hashes del entregable de checkpoints antes y después. Los cuatro archivos F anteriores, fuentes y referencias A/H no se modificaron.
- No queda ningún checkpoint abierto de F_bridge ni proceso poblacional activo. Las campañas completas conservan `campaign.json.gz` y `summary.json`.
- No se ha realizado la auditoría fría de tres semillas (`diagnostics/audit_capped.py`), ni repetido la suite 122/122. La auditoría fría queda pendiente según protocolo; esta verificación de registros no equivale a volver a ejecutar los evaluadores ni a demostrar determinismo en otra arquitectura. No se han consumido semillas confirmatorias.
- Telemetría: CPU nueva 2998.306 s, total F 3940.315 s. No se mide separadamente E/S en esta corrida ni RSS pico por campaña; no se utiliza como criterio de Gate 1.

## 9. Veredicto y decisión siguiente

| Requisito | Resultado | Estado |
|---|---|---|
| ≥83/120 transfer | 86/120 | PASS |
| Transfer U ≤11.239.388.593 | 13.103.704.104 | FAIL |
| 0 regresiones por compresión | 0 detectadas en F_bridge | PASS en F_bridge |
| 0 fallos de cierre | 0 | PASS |
| Auditoría fría 3 semillas | No realizada | Pendiente |
| F_bridge_stitch | 0/20 | No lanzado |

**NO-GO del bloque F_bridge; Sprint 2 bloqueado.** Gate 1 completo no se ha evaluado porque la matriz se ha detenido deliberadamente en virtud del corte acordado. No debe interpretarse como falsación de F_bridge_stitch ni del proyecto RSI. Sí queda refutada la suficiencia del paquete F_bridge actual para el umbral conjunto.

Siguiente intervención recomendada, no implementada: una ablación preespecificada de F_dom sobre el mismo núcleo F_bridge, acompañada de diagnóstico de diferimiento temprano y cambio de escala. No endurecer el puente a ciegas: la muestra de aprobaciones ya no exhibe aumentos de U local. Medir su capacidad predictiva fuera del banco de seis tareas mediante bancos de diagnóstico disjuntos, sin abrir reservas piloto/confirmatorias ni usar transferencia como recompensa. Conservar A/H/F originales; toda variante nueva tendrá directorio, manifiesto, presupuesto y registro propios. No convertir la selección de una variante en confirmación científica sobre las semillas diagnósticas utilizadas.

## 10. Evidencias y reproducción del análisis

En el paquete: `results_F_capped/F_bridge/{60332..60351}/campaign.json.gz` y `summary.json`; `analysis_F_bridge/summary.json` (incluye 77 eventos puente y todos los resultados), `completed_seeds.csv`, `summarize_bridge.py`; `logs/bridge_resume/run.log`, `integrity_after.log`, `analysis.log` y `preflight.log`; manifiesto nuevo `SHA256SUMS_F_BRIDGE.txt`. Los controles reutilizados están referenciados por `results_F_capped/reused_controls.json`; para una auditoría independiente completa de A/H se necesita adicionalmente `RSI_R_3_0_Core_Fase_1_AH_20x20_COMPLETO.zip`.

```bash
sha256sum -c SHA256SUMS_F_BRIDGE.txt
python3 -B analysis_F_bridge/summarize_bridge.py
```

El segundo comando solo lee/verifica registros y reconstruye los agregados; no repite aprendizaje ni altera fuentes. Las tablas de este informe se derivan de la evidencia archivada.

