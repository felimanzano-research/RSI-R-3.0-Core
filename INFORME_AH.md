# RSI-R-3.0-Core — Fase 1 / F.0-AH: revalidación instrumentada de controles

**Estado:** COMPLETA. 40/40 campañas; 800/800 generaciones. Semillas diagnósticas 60332–60351, 20 generaciones por semilla. No se ha utilizado ninguna semilla confirmatoria ni del piloto.

## 1. Objetivo y alcance

Medir A (`A_R21_no_stitch`) y H (`H_E1_no_stitch`) con la unidad lógica F.0 congelada, manteniendo el criterio de promoción histórico. Esta es una revalidación de referencias; **no** es la ejecución de F_bridge, F_dom o F_both. Se ejecuta sin límite adicional de U, con los presupuestos locales y de seguridad históricos. Una comparación a igualdad de presupuesto integral requerirá una política de asignación fijada antes de ejecutar F, y controles adecuadamente presupuestados. El aprendiz no consulta las etiquetas ocultas. Los bancos held/transfer son diagnósticos históricos, no las reservas finales de confirmación.

## 2. Integridad, configuración y método

Se extrajo F.0 del ZIP original y se verificó su SHA256SUMS.txt. Los 80 archivos históricos A/H (JSON comprimido y resumen por semilla) se cotejaron con el manifiesto de Fase 0. Las ocho pruebas de contabilidad F.0 pasaron de nuevo. El código y los pesos de F.0 permanecen congelados: F0-events-v3, U = 576·vm_steps + 373·obs_ops + 635·qf_lia_ops. El SHA-256 de la calibración es 11bab7db79e173c4080c45bdc368faf06501591aaf51ebdfa75671c2d6eb2403. Python 3.13.5, AMD EPYC 9V74, límite cgroup de 4 CPU y 4 GiB; ejecución con cuatro trabajadores, y dos A pausados temporalmente mientras se ejecutaban las dos primeras H, luego reanudados. No se cambia el código ni la configuración de los trabajos al alterar su orden.
El ejecutor comprueba por campaña la configuración histórica, recalcula el digest de linaje, compara cada registro generacional después de excluir exclusivamente la telemetría y los tiempos, y registra el digest de los costes por separado. El resumen adicional comprueba hashes de archivo, fórmulas de U, digest de contadores y las 20 generaciones por campaña. Se incluye un segundo verificador frío desde JSON (`report_AH_metered.py`); no se confunde su disponibilidad con su ejecución íntegra. No se han realizado nuevas auditorías semánticas integrales en este paso.

## 3. Estado de ejecución

| Brazo | Campañas (objetivo 20/20) | Generaciones (objetivo 400 por brazo) | Paridad generacional |
|---|---|---|---|
| A | 20 | 400 | 400 |
| H | 20 | 400 | 400 |
| Total | 40 | 800 | 800 |

## 4. Totales de las campañas completas

**Los totales de A y H no se comparan directamente si sus tamaños muestrales difieren.** La comparación pareada se encuentra en el apartado siguiente.
| Indicador | A | H |
|---|---|---|
| Tareas held resueltas G20 | 8 | 7 |
| Tareas transfer resueltas G20 | 84 | 84 |
| Expansiones held G20 | 8.326 | 7.427 |
| Expansiones transfer G20 | 26.098 | 32.694 |
| Expansiones objeto de aprendizaje | 2.672.436 | 2.185.741 |
| Expansiones meta de aprendizaje | 8.947 | 187.618 |
| Pasos VM aprendizaje | 36.161.198 | 87.616.627 |
| Operaciones observacionales aprendizaje | 2.619.125.173 | 2.884.497.553 |
| Operaciones QF_LIA aprendizaje | 6.452.400 | 528.377.622 |
| U aprendizaje, 20 generaciones | 1.001.859.813.577 | 1.461.904.554.391 |
| U held, G20 | 2.624.882.947 | 2.272.901.388 |
| U transfer, G20 | 10.704.179.613 | 13.376.039.268 |
| U held, todas las generaciones | 55.334.687.293 | 47.625.472.472 |
| U transfer, todas las generaciones | 224.723.366.256 | 276.221.974.146 |
| Mediana U aprendizaje/generación | 2.207.120.704.5 | 3.158.231.165.5 |
| P90 U aprendizaje/generación | 4.103.082.250 | 4.921.182.452 |
| Máximo U aprendizaje/generación | 6.491.643.751 | 19.538.516.933 |
| CPU campañas (s) | 2164.69 | 2635.14 |
| CPU aprendizaje medido (s) | 1608.02 | 2003.33 |
| U/CPU aprendizaje (ns) | 0.6230 | 0.7297 |

El coste lógico de evaluación científica se contabiliza aparte del coste del aprendiz. Los agregados de held/transfer de las 20 generaciones no incluyen la evaluación del ancestro G0. El CPU total de campaña incluye preparación/evaluaciones internas al runner, pero no la comprobación histórica y la compresión posterior a `run_campaign`. RSS es pico de proceso, no memoria incremental por generación; puede reflejar campañas previas ejecutadas por el mismo trabajador.

## 5. Contrastes por semilla emparejada

Semillas presentes en ambos brazos: **20/20**. Los contrastes son diagnósticos, no inferencia confirmatoria.
| Métrica | A | H | H−A | Δ relativo | H<A | H=A | H>A |
|---|---|---|---|---|---|---|---|
| learning_U | 1.001.859.813.577 | 1.461.904.554.391 | 460.044.740.814 | +45.92 % | 0 | 0 | 20 |
| learning_cpu_ns | 1.608.024.035.481 | 2.003.325.083.757 | 395.301.048.276 | +24.58 % | 0 | 0 | 20 |
| held_U_G20 | 2.624.882.947 | 2.272.901.388 | -351.981.559 | -13.41 % | 14 | 4 | 2 |
| transfer_U_G20 | 10.704.179.613 | 13.376.039.268 | 2.671.859.655 | +24.96 % | 4 | 4 | 12 |
| held_solved_G20 | 8 | 7 | -1 | -12.50 % | 2 | 17 | 1 |
| transfer_solved_G20 | 84 | 84 | 0 | +0.00 % | 1 | 18 | 1 |
| held_expansions_G20 | 8.326 | 7.427 | -899 | -10.80 % | 15 | 4 | 1 |
| transfer_expansions_G20 | 26.098 | 32.694 | 6.596 | +25.27 % | 4 | 4 | 12 |

Las columnas H<A y H>A describen dirección numérica, no automáticamente mejora/retroceso: cobertura y coste tienen direcciones deseables distintas.

## 6. Datos individuales

| Brazo | Semilla | Paridad/20 | U aprendizaje | U held G20 | U transfer G20 | Held resueltas | Transfer resueltas | CPU s |
|---|---|---|---|---|---|---|---|---|
| A_R21_no_stitch | 60332 | 20 | 55.879.523.112 | 140.849.093 | 315.043.740 | 0 | 4 | 105.50 |
| A_R21_no_stitch | 60333 | 20 | 50.997.901.635 | 208.911.178 | 933.314.109 | 1 | 3 | 112.06 |
| A_R21_no_stitch | 60334 | 20 | 47.252.672.316 | 161.788.516 | 296.988.643 | 1 | 2 | 91.77 |
| A_R21_no_stitch | 60335 | 20 | 48.415.780.152 | 98.022.521 | 395.526.136 | 0 | 4 | 95.33 |
| A_R21_no_stitch | 60336 | 20 | 41.884.596.441 | 238.083.062 | 775.355.352 | 0 | 4 | 98.91 |
| A_R21_no_stitch | 60337 | 20 | 38.679.327.964 | 103.096.204 | 329.046.480 | 0 | 4 | 90.34 |
| A_R21_no_stitch | 60338 | 20 | 39.874.524.914 | 165.970.872 | 310.385.239 | 0 | 3 | 91.83 |
| A_R21_no_stitch | 60339 | 20 | 53.102.066.481 | 124.832.032 | 461.970.599 | 1 | 5 | 128.67 |
| A_R21_no_stitch | 60340 | 20 | 48.020.531.571 | 104.518.070 | 429.351.362 | 0 | 5 | 100.43 |
| A_R21_no_stitch | 60341 | 20 | 57.962.141.475 | 79.117.905 | 408.568.484 | 0 | 2 | 116.27 |
| A_R21_no_stitch | 60342 | 20 | 64.245.530.926 | 144.705.837 | 516.938.085 | 0 | 4 | 128.26 |
| A_R21_no_stitch | 60343 | 20 | 49.915.268.923 | 43.066.512 | 620.449.251 | 0 | 5 | 110.07 |
| A_R21_no_stitch | 60344 | 20 | 47.499.180.685 | 105.443.519 | 436.387.243 | 0 | 5 | 108.52 |
| A_R21_no_stitch | 60345 | 20 | 48.479.570.118 | 187.504.484 | 699.950.122 | 1 | 5 | 105.58 |
| A_R21_no_stitch | 60346 | 20 | 54.348.842.060 | 132.194.477 | 873.299.337 | 1 | 5 | 117.59 |
| A_R21_no_stitch | 60347 | 20 | 54.956.531.368 | 151.675.862 | 288.532.483 | 0 | 5 | 106.44 |
| A_R21_no_stitch | 60348 | 20 | 51.688.246.723 | 177.445.807 | 637.268.388 | 2 | 6 | 118.26 |
| A_R21_no_stitch | 60349 | 20 | 43.889.934.721 | 91.308.795 | 888.407.369 | 0 | 3 | 108.99 |
| A_R21_no_stitch | 60350 | 20 | 52.165.254.949 | 63.315.432 | 595.651.379 | 0 | 4 | 114.87 |
| A_R21_no_stitch | 60351 | 20 | 52.602.387.043 | 103.032.769 | 491.745.812 | 1 | 6 | 115.00 |
| H_E1_no_stitch | 60332 | 20 | 63.649.523.375 | 100.760.828 | 256.986.840 | 0 | 4 | 117.58 |
| H_E1_no_stitch | 60333 | 20 | 67.411.479.685 | 146.987.006 | 799.253.639 | 1 | 4 | 138.90 |
| H_E1_no_stitch | 60334 | 20 | 64.004.387.055 | 161.788.516 | 296.988.643 | 1 | 2 | 119.18 |
| H_E1_no_stitch | 60335 | 20 | 65.733.661.638 | 98.022.521 | 395.526.136 | 0 | 4 | 127.29 |
| H_E1_no_stitch | 60336 | 20 | 58.236.569.149 | 168.472.695 | 672.450.371 | 0 | 4 | 115.33 |
| H_E1_no_stitch | 60337 | 20 | 64.690.494.178 | 86.886.932 | 513.817.843 | 0 | 4 | 119.72 |
| H_E1_no_stitch | 60338 | 20 | 54.476.675.790 | 133.240.991 | 463.751.418 | 0 | 3 | 111.05 |
| H_E1_no_stitch | 60339 | 20 | 66.600.109.870 | 119.256.748 | 831.706.720 | 0 | 5 | 138.08 |
| H_E1_no_stitch | 60340 | 20 | 59.139.471.723 | 102.034.960 | 623.234.346 | 0 | 5 | 119.51 |
| H_E1_no_stitch | 60341 | 20 | 67.203.848.392 | 80.879.629 | 602.395.706 | 0 | 2 | 131.66 |
| H_E1_no_stitch | 60342 | 20 | 146.667.140.147 | 144.705.837 | 516.938.085 | 0 | 4 | 160.22 |
| H_E1_no_stitch | 60343 | 20 | 64.809.423.537 | 50.886.763 | 1.063.896.561 | 0 | 5 | 142.78 |
| H_E1_no_stitch | 60344 | 20 | 58.350.405.333 | 88.373.835 | 883.929.501 | 0 | 5 | 127.84 |
| H_E1_no_stitch | 60345 | 20 | 69.676.314.715 | 139.252.812 | 791.122.520 | 0 | 5 | 139.56 |
| H_E1_no_stitch | 60346 | 20 | 69.793.512.802 | 118.596.510 | 913.188.097 | 1 | 5 | 139.12 |
| H_E1_no_stitch | 60347 | 20 | 62.439.306.607 | 151.675.862 | 288.532.483 | 0 | 5 | 113.39 |
| H_E1_no_stitch | 60348 | 20 | 70.476.948.857 | 143.057.328 | 1.050.680.887 | 3 | 6 | 147.52 |
| H_E1_no_stitch | 60349 | 20 | 154.249.497.922 | 84.427.115 | 757.960.729 | 0 | 3 | 161.87 |
| H_E1_no_stitch | 60350 | 20 | 68.390.529.575 | 55.624.917 | 719.282.339 | 0 | 4 | 130.36 |
| H_E1_no_stitch | 60351 | 20 | 65.905.254.041 | 97.969.583 | 934.396.404 | 1 | 5 | 134.20 |

## 7. Calibración: advertencia de validez externa

El ensayo de calibración V4 estimó un cociente medio predicción/CPU de 0,8275 para la familia de generaciones. En la nueva ejecución paralela, A presenta un cociente agregado diferente. No se cambian pesos ni umbrales a posteriori. Los contadores son deterministas, pero la CPU puede variar por concurrencia, memoria, caché y distribución de cargas. Esta desviación exige comprobar la unidad en cargas aisladas representativas de A/H y, más adelante, del banco puente antes de interpretar el margen lógico del 5 % como diferencia de rendimiento físico. No se afirma que U represente exactamente la CPU. El cociente agregado y el promedio por carga de calibración no son el mismo estimador.

## 8. Presupuesto y siguientes pasos

No se fija todavía un presupuesto común ni se demuestra no-inferioridad. Deben completarse y verificar ambas poblaciones, examinar la distribución de U por generación y definir el tratamiento de agotamiento (el runner actual aborta la campaña en lugar de producir una transición parcial). La medición de U sin límite no equivale a una campaña con límite. Después, preservar la comparación a igual presupuesto y ejecutar las intervenciones F siguiendo el protocolo rector. Gate 1 no está superado. No se han modificado las compuertas, la gramática, la biblioteca ni el banco de validación.

## 9. Reproducción

Consultar README_AH.md. Los registros completos, resúmenes, CSV, hashes, calibración congelada y scripts acompañan el paquete. Las referencias históricas proceden del ZIP de Fase 0, que no se duplica en este entregable.

## 10. Interpretación técnica y decisión de cierre

Las 40 campañas han terminado y las 800 generaciones son nuevas, con paridad semántica registrada por el runner en todos los casos. Se han verificado 40 hashes de archivo, 40 digest de contadores y 2.400 identidades de la fórmula de U (aprendizaje, held y transfer por generación). Los 245 archivos de F.0 permanecen íntegros. El contraste pareado muestra que H aumenta el coste lógico de aprendizaje en **todas las veinte semillas** (+45,92 % en total); la CPU de aprendizaje aumenta un 24,58 %. En G20, el coste lógico de held disminuye 13,41 %, pero con una tarea menos resuelta; transferencia conserva 84/120 resueltas y aumenta 24,96 % en U. El control de escala es por tanto una prioridad real, no un artefacto de contar expansiones objeto. La ventaja de H en diversidad no se demuestra rentable aquí.

La cifra de 187.618 expansiones meta de H es el contador padre F.0, no el indicador histórico de 147.937 de la búsqueda principal. El código carga `meta_exp` en `search.best_first` para cualquier Scheduler de dominio meta; incluye los ensayos auxiliares de calibración de `meta_search.py` además de la búsqueda principal. No hay que comparar directamente esos dos contadores como si tuvieran la misma cobertura. La paridad de registros excluye la telemetría añadida, no modifica la búsqueda.

A alcanza un máximo de 6.491.643.751 U por generación (60339, transición 12); H alcanza 19.538.516.933 U (60342, transición 19). Una cuota fija escogida de la mediana de A truncaría muchas generaciones H; fijar el máximo de H tampoco garantiza que F, que añade un banco puente, quede dentro de ese límite. La comparación posterior debe definir un presupuesto integral y tratamiento de agotamiento antes de correr las variantes, no inferir equivalencia por contar 20 generaciones.

La relación agregada U/CPU de aprendizaje medida es 0,6230 en A y 0,7297 en H; ambas son inferiores al 0,8275 medio de las generaciones de validación V4, con diferente composición de cargas y ejecución concurrente. La discrepancia no prueba que la unidad lógica sea indeterminista ni permite atribuir el sesgo únicamente al paralelismo. Conviene verificar cargas A/H y puente aisladas con la instrumentación congelada; si se necesita versionar U, repetir ambos controles bajo la nueva versión. El presupuesto lógico no debe confundirse con nanosegundos físicos.

El verificador adicional `report_AH_metered.py` fue iniciado sobre una subpoblación y se interrumpió por límite de tiempo de la llamada, después de verificar A/60332; no se presenta como auditoría adicional de 40 campañas. El runner original sí completó las comparaciones de paridad y el recálculo de digest de linaje en las 40. El informe de agregación se obtuvo con `summarize_AH.py`, que verifica los hashes y las identidades de U sobre los resúmenes guardados. No quedan procesos de campaña ejecutándose. Gate 1 permanece pendiente: no se han implementado ni ejecutado las variantes F ni se ha probado la no-inferioridad a presupuesto común.
