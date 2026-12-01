# RSI-R-3.0-Core — Sprint 1: implementación, validación y evaluación de `F_escape`

**Base experimental:** Sprint 1 (`R-2.2-F`), corrección posterior a `F_bridge`.  
**Intervención:** `escape_mode='heuristic_v1'`.  
**Especificación:** `especificacion_precomprometida_e_implementacion_de_f_escape.md` y revisión técnica posterior.  
**Base congelada:** `RSI_R_3_0_Core_Sprint1_F_bridge_COMPLETO.zip`, SHA-256 `b790c71a04126eb752d1b791081a2061542d1353e971b89df639f8eb4579eeb1`.  
**Semillas autorizadas:** exclusivamente diagnósticas 60332–60351. No se utilizan piloto ni confirmatorias.  
**Estado de salida:** consultar el cierre de ejecución y Gate 1 al final de este informe. No equivale por sí mismo a demostrar RSI recursiva.

## 1. Justificación causal y alcance de la intervención

El brazo previo `F_bridge` (20/20) alcanzó 86/120 tareas transferidas pero 13.103.704.104 U, +22,42 % frente a A. La autopsia mostró dos barreras: 153/156 eventos con `queue=undecided` examinados después de G3 fueron rechazados por `HindsightFilter`, y 48/48 coadaptaciones exactas examinadas recibieron rechazo `insufficient_resolution`. Las doce comparaciones contrafactuales aisladas mejoraron el puente, pero ninguna superó conjuntamente los filtros locales ordinarios. No debe inferirse que todos los candidatos de escape vayan a generalizar: las cuatro semillas y el puente fijo por semilla implican dependencia estadística. Los 12 contrafactuales aportan evidencia de accesibilidad y evaluación, no confirmación independiente.

`F_escape` ataca el acceso a candidatos rechazados y la comparación entre escalas, en lugar de prohibir comportamientos de `prune`. No se añade F_dom ni se ejecuta Stitch. Se introducen conjuntamente selección de candidatos de escape, admisión alternativa y ranking común. Por ello una mejora del brazo completo no permite identificar por separado el efecto causal de las tres piezas. El criterio sigue diseñado externamente; no es una demostración de que el sistema descubra de manera autónoma su propia regla metacognitiva.

## 2. Invariantes y congelación

- Tarifa `U=576·vm_steps+373·obs_ops+635·qf_lia_ops` (`F0-events-v3`). `obj_exp` y `meta_exp` se preservan como contadores lógicos adicionales; U no es tiempo físico.
- 6.500.000.000 U/generación y 72.000.000.000 U/campaña. Se preserva la reserva transaccional de cierre `min(250.000.000, L_eff//10)`. La evaluación de cada banco y la referencia puente se cargan al mismo Ledger padre; no hay novena evaluación ni saldo cognitivo separado.
- Configuración productiva: `meta_limit=24`, `meta_budget=400`, `max_evals=8`, `mutation_depth=1`, `slots_e1`, `batch`, `pareto_u`, `use_val_bridge=True`, `transactional=True`, `use_stitch=False`.
- Las decisiones utilizan exclusivamente información observacional (proyección sin `solved`, etiquetas ocultas o diagnósticos de held/transfer como recompensa). Se conserva la separación de bancos. Los resultados de transferencia sirven para dictamen ex post.
- Se preserva la política de truncamiento: se descarta un candidato parcialmente evaluado; si hay ganador completo, se intenta cerrar con la reserva original. No se transforma un truncamiento en aceptación.
- La población histórica de 60 campañas permanece inmutable, incluyendo los 38 controles reutilizados por referencia y las 22 campañas presentes físicamente en el ZIP. No se modifica la calibración ni el banco de reservas.

Se comprobó el SHA del ZIP original y sus 245 entradas de manifiesto antes del parche. Comparando después la versión de trabajo con ese manifiesto, los únicos cambios son los siete fuentes autorizados, sin archivos anteriores ausentes. Los manifiestos previos se conservan como evidencia histórica, no se reescriben para aparentar coincidencia con el código nuevo.

## 3. Modificaciones por módulo

| Fuente | Líneas añadidas / retiradas (diff) | Contrato |
|---|---:|---|
| `rsi_r_2/tasks.py` | +36 / −0 | `escape_local_metrics`, `escape_local_check`, `escape_3bank_comparison`; preserva ambos comparadores históricos. |
| `rsi_r_2/meta_selection.py` | +22 / −2 | Selección K, reserva de plaza, ranking `three_bank_u`, transición de memoria. |
| `rsi_r_2/meta_search.py` | +146 / −9 | Pool, ruta, cortocircuito, contabilidad, selección, telemetría y auditoría específica. |
| `rsi_r_2/rsi.py` | +6 / −0 | Configuración validada y transporte de memoria; omisión de campos nuevos en `off`. |
| `rsi_r_2/campaign.py` | +11 / −2 | Validación de configuración, continuidad de rotación y auditoría. |
| `checkpoint_manager.py` | +13 / −0 | Validación del estado de rotación en lectura/escritura, en identidad de variante. |
| `run_capped_population.py` | +22 / −6 | Registro de brazo, state condicionado, recuperación y verificación de continuidad. |

El diff completo se conserva en `DIFF_F_BRIDGE_TO_ESCAPE.patch`. No se modifica `meta_frontier.py`, `hindsight.py`, `policy.py`, `search.py`, el generador de bancos, `resource_meter.py` ni las primitivas, y no se añaden dependencias externas. El análisis AST del grafo de imports internos antes/después muestra 24 módulos y 93 aristas en ambos casos, sin aristas añadidas o retiradas. Se conserva el chequeo histórico de dependencias de las pruebas.

## 4. Pool de escape, identidad y ordenación

`HindsightFilter.evaluate_policy` conserva su implementación y su veredicto; `filter_decisions` sigue registrando `hindsight_rejected` con `passed=False`. El pool solo recoge candidatos estructuralmente admisibles, distintos del incumbente, no equivalentes al archivo o candidatos ordinarios vistos, de clase `object_only` y con componentes meta idénticos. Exige motivo exacto `insufficient_resolution` y cero `premature_ancestor_deferrals`.

Se emplea la firma CEGAR dentro de la arena actual para deduplicar semánticamente el pool, y una representación textual determinista del AST normalizado (tuplas de `Policy.from_body`, `repr(pol.body)`) para persistir la identidad estructural entre arenas. Los IDs enteros de CEGAR no se persisten: son dependientes del orden de inserción y no representan identidad global. Si una firma aparece finalmente como candidato ordinario aceptado por el filtro, se excluye su equivalente del pool de escape. No se comprueba el nombre de un operador concreto para autorizar el candidato.

La selección minimiza `(nodes, -n_changed_slots, -resolved_count, discovery_index)`, excluyendo las firmas ya intentadas. La memoria registra únicamente evaluaciones que alcanzaron un veredicto terminal, incluida una negativa por cortocircuito, y se reinicia a vacío al cambiar `policy.key`. Un truncamiento por presupuesto, antes o durante una evaluación, no añade firma. Esta distinción evita que el sistema quede bloqueado por candidatos cuyo coste no pudo financiarse.

**Precisión observada de ingeniería:** `meta_budget=400` limita expansiones del buscador, no el número de términos completos escaneados. En la frontera histórica aislada 60339/G4 aparecieron 1.092 eventos escaneados y 854 eventos elegibles antes de deduplicación. Por tanto, el tope defensivo de 512 entradas de la especificación sí puede activarse. Se conserva dicho tope y el orden de descubrimiento; no se cambia el presupuesto ni se reinterpretan los conteos de expansiones. `pool_detected_count` se informa antes de deduplicar/acotar y `pool_unique_count` se informa sobre el pool retenido.

## 5. Evaluación y selección

La reserva de una plaza solo se aplica cuando existe candidato no intentado. Se calcula primero el plan ordinario con el mismo algoritmo; se retienen como máximo siete y se inserta el candidato de escape en la posición `min(1,len(plan_ordinario))`. Se conserva la API histórica de `evaluation_plan` que devuelve índices; el índice del candidato de escape es un índice adicional al conjunto de términos ordinarios, y sus metadatos de plaza y desplazamiento se guardan en la telemetría. Esto evita cambiar la interfaz de la rama `off`. No se altera el orden relativo ordinario. La auditoría reconstruye la asignación y verifica la identidad del índice adicional.

La ruta de escape no requiere una ganancia de coste local. En dev y val se exige cobertura no trivial y no inferior, pérdida de IDs igual a cero, no inflación de puertas DAG ni nodos comprimidos sobre tareas consistentes comunes. Si falla dev no se evalúa val; si falla val no se evalúa el puente. En el puente se exige cobertura no inferior, reducción estricta de U y expansiones no superiores. Finalmente se exige reducción estricta de la suma de los tres U. Las referencias puente se cachean como máximo una vez por metabúsqueda. El gasto de candidato se informa separado del gasto de referencia compartida, incluso si una evaluación queda interrumpida.

`select_winner` en modo activo mantiene la precedencia alternante objeto/meta. Entre candidatos objeto aceptados, incluidos los ordinarios, ordena por `(-C_bridge, -C_val, U_dev+U_val+U_bridge, E_val, nodes, eval_index)`. No se da preferencia nominal a la ruta de escape. `off` sigue utilizando el ranking anterior. La reserva de cierre y el conjunto de candidatos completamente evaluados antes del truncamiento no cambian.

## 6. Persistencia y compatibilidad

`RSIConfig.record()` incluye `escape_mode` solamente cuando no es `off`. `state(...)` añade `escape_tried_sigs` únicamente en modo activo, como lista ordenada de firmas normalizadas. No añade `escape_mode` al estado; este está en la identidad de configuración del diario activo. El runner restaura el estado, verifica su SHA, transporta la memoria a `evolve_generation` y la persiste solo después de finalizar la transición. En transiciones nulas se conserva exactamente el estado anterior. El verificador revisa la continuidad `before/after` por generación y la presencia/ausencia de los campos según la variante. El gestor SQLite comprueba la forma y unicidad de la memoria al escribir/leer y mantiene la cadena SHA-256 anterior.

El modo off no cambia los diccionarios históricos ni sus hashes lógicos. **Esto no implica que un diario SQLite abierto de una versión de fuentes antigua sea compatible**: la identidad del checkpoint incluye también el hash de los fuentes y de Python. La protección contra reanudación cruzada es deliberada. No existían diarios activos de F_bridge al comenzar este trabajo; sus 20 archivos publicados se conservan. Se conserva el formato histórico de la campaña cuando la intervención está desactivada.

## 7. Auditoría y telemetría

En modo activo el registro `meta_search.escape_telemetry` incluye pool, conteos, firma/cuerpo seleccionados, posición, ordinario desplazado, estado de evaluación, motivo exacto, U del candidato, U de referencia compartida, deltas por banco, victoria y listas de intentos antes/después. En modo off se omite enteramente. La auditoría recalcula los veredictos de candidatos evaluados y del pool retenido, comprueba ámbito objeto y equivalencia, reconstruye admisión de tres bancos, verifica cortocircuito, aritmética de U completado, plan, ganador y reset de la rotación. Para campañas completas, se comprueba continuidad de la memoria y estado inicial vacío. La auditoría fría verifica los contadores registrados y las observaciones; no equivale a repetir toda la búsqueda desde cero.

Para calcular el indicador de regresión por compresión se conserva la definición preexistente: promociones ordinarias con motivo de compresión/parsimonia y aumento de U o expansiones. La vía de escape tiene motivo propio y una exigencia de ahorro global; incrementos locales de U admitidos por diseño se informan separadamente, sin presentarlos como ganancias locales. No se altera el umbral de Gate 1.

## 8. Estrategia de prueba y criterios de lanzamiento

Las 122 pruebas históricas deben ejecutarse de nuevo en una única invocación, además de `test_F0` (8), `test_F1_fast` (11), `test_checkpoints` (5) y `test_F_escape` (10). Total 156. El lanzador comprueba conteo exacto, retorno cero, resultado `OK`, DAG sin cambios y coincidencia del manifiesto de fuentes de la sesión. No utiliza los logs de la versión anterior como aprobación.

Los diez casos nuevos incluyen una reproducción de las dos primeras generaciones históricas de 60332 en `off`, pureza del filtro en frontera real, los doce contrafactuales, rotación, agotamiento, cortocircuito con Ledger real, truncamiento inyectado a mitad de puente, ranking común, alteración de etiquetas ocultas con distintos `PYTHONHASHSEED` y reanudación SQLite de una campaña corta en procesos independientes. Para el ensayo de los doce contrafactuales, el JSON histórico conserva estadísticas suficientes agregadas, no todas las filas; el test construye fixtures que preservan esos agregados exactos y los IDs de cobertura disponibles. No se presentan esas asignaciones de filas sintéticas como nuevos datos observados. Los dos rechazos previstos siguen siendo 60344/G14 y 60351/G12 por inflación Occam. El resto de los tests reales utiliza los bancos canónicos y estados históricos en un directorio de validación, no en la población nueva.

La inyección de fallo en dev y de `BudgetExhausted` en el puente es exclusivamente de test. Las campañas productivas no tienen mocks, límites reducidos de prueba ni manipulación de datos. Se realizó una exploración preliminar antes de congelar el código; los logs interrumpidos y la primera frontera se conservan con etiqueta preliminar. La aprobación depende exclusivamente de la sesión de validación final del código congelado, no de esa exploración.

## 9. Plan poblacional y decisión precomprometida

Solo se autoriza `F_escape`, 20 semillas y 20 generaciones, en `results_F_escape`. Los registros parciales se pueden reanudar mediante el diario SQLite, pero no se incluyen como G20 en los agregados. Si la población no está completa, Gate 1 sigue sin evaluar.

Umbrales cuantitativos congelados: cobertura transfer ≥83/120, `transfer_U` ≤11.239.388.593, cero regresiones por compresión, cero fallos de cierre y deriva pico→G20 en menos de 5/20 semillas. Se incluye el punto semilla G0 al calcular el pico, conforme al análisis histórico. Solo si se cumplen los cinco se ejecuta auditoría fría en tres semillas, dos con promoción de escape. La elección se fija sin considerar su resultado de transferencia: primera y última semilla con promoción, más la semilla restante más próxima al centro del intervalo. Si no hay dos semillas con promoción, no se cumple ese requisito. Si falla un umbral cuantitativo no se ejecuta Stitch ni Sprint 2.

El coste de aprendizaje, cobertura/coste held, distribución pareada con A/H/F, gasto en escape sin promoción, truncamientos, motivo de rechazo y transferencia antes/después de promociones se informan como diagnóstico, sin convertir observaciones de las semillas diagnósticas en confirmación científica. El grupo completo compara un paquete de intervenciones; una ablación futura sería necesaria para atribuir efectos a cada pieza.

## 10. Cierre de la validación definitiva

| Suite | Esperadas | Ejecutadas | Código de salida | Resultado | Tiempo (s) |
|---|---:|---:|---:|---|---:|
| `regression` | 122 | 122 | 0 | OK | 354.565 |
| `F0` | 8 | 8 | 0 | OK | 1.789 |
| `F1` | 11 | 11 | 0 | OK | 7.304 |
| `checkpoints` | 5 | 5 | 0 | OK | 15.588 |
| `F_escape` | 10 | 10 | 0 | OK | 97.489 |

**Total definitivo: 156/156.** Los logs y códigos de salida se conservan en `logs/escape_validation/`. La ejecución preliminar 10/10 no sustituye a la sesión definitiva.

- Paridad off de las dos primeras generaciones 60332: digest semántico de prefijo `3797746f9ff4e1da960f22849e09d8e1015b832fa2b20d3c7cb38de6553d81e5`; SHA lógico `eceee98b9b1e652c221ad1662a236221ca4428c84d13414886c8d5b9a99c757d`.
- Invariancia conjunta a etiquetas ocultas y semillas de hash 1/2: SHA lógico `d3114a180466ba85e1185bc1911409323f7c5e214e1618f702ab51ba152ced68`.
- La campaña corta reanudada desde procesos independientes con hashseeds diferentes produjo memoria de rotación con 0, 1 y 2 firmas; el estado lógico y digest final coincidieron con la ejecución continua. Se verificaron ambos sentidos de incompatibilidad entre diarios `off` y activos.
- Se rechazaron exactamente 60344/G14 y 60351/G12 en el test retrospectivo; los otros diez casos pasaron.
- Se forzó un rechazo en dev, verificando el cortocircuito y la identidad de U, y un `BudgetExhausted` a mitad del puente, verificando que el parcial no llega al selector ni a la memoria de intentos.

### 10.1 Frontera real aislada de validación (no población)

En 60339/G4 se detectaron 854 eventos elegibles y se retuvieron 512 firmas únicas. La plaza fue 1 (base cero). El candidato de escape superó el predicado de tres bancos, pero no ganó la selección; el ganador ordinario no fue desplazado artificialmente. U del candidato: 654.412.837; referencia puente compartida: 508.185.665; delta agregado: -122.000.389 U. U de aprendizaje de la transición: 4.680.615.072. El registro completo se incluye como evidencia.

## 11. Ejecución poblacional

Código de salida del proceso poblacional: `0`. Campañas finales publicadas y verificadas: **20/20**. Transiciones finales publicadas: 400/400. Prefijos parciales verificados: 0 (0 transiciones).

Matriz de controles históricos: A 20/20, H 20/20, F_bridge 20/20. F_escape 20/20. No se mezcla ningún prefijo parcial con G20; no se ha ejecutado F_bridge_stitch ni F_escape_stitch.

### 11.1 Comparación pareada sobre el subconjunto completo

| Indicador | A | H | F_bridge | F_escape |
|---|---:|---:|---:|---:|
| Transfer resueltas | 84 | 85 | 86 | 85 |
| Transfer U | 10.704.179.613 | 13.262.447.963 | 13.103.704.104 | 10.028.741.528 |
| Held resueltas | 8 | 7 | 7 | 8 |
| Held U | 2.624.882.947 | 2.203.890.015 | 2.177.467.560 | 2.335.073.491 |
| Aprendizaje U | 1.001.859.813.577 | 1.304.487.894.158 | 1.372.269.348.656 | 1.435.986.290.186 |

| Comparación | Delta agregado U transfer | Mediana de ratio pareado | Menor / igual / mayor U |
|---|---:|---:|---:|
| F_escape vs A_capped | -6,31 % | 1.000000 | 7 / 8 / 5 |
| F_escape vs H_capped | -24,38 % | 0.833021 | 11 / 8 / 1 |
| F_escape vs F_bridge | -23,47 % | 0.803539 | 11 / 8 / 1 |

### 11.2 Resultados por semilla

| Semilla | Transfer res. | Transfer U | Delta U frente a A | Delta U frente a F_bridge | Aprendizaje U | Escape eval. | Escape promos. | Pico |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 60332 | 4/6 | 256.986.840 | -58.056.900 | 0 | 71.758.582.885 | 15 | 1 | 4 |
| 60333 | 4/6 | 453.545.462 | -479.768.647 | -345.708.177 | 71.758.772.609 | 14 | 1 | 4 |
| 60334 | 2/6 | 296.988.643 | 0 | 0 | 71.758.720.113 | 16 | 1 | 2 |
| 60335 | 4/6 | 395.526.136 | 0 | 0 | 71.832.899.566 | 16 | 1 | 4 |
| 60336 | 5/6 | 420.510.663 | -354.844.689 | -229.390.213 | 71.758.812.001 | 19 | 2 | 5 |
| 60337 | 4/6 | 513.817.843 | 184.771.363 | 0 | 71.921.438.124 | 13 | 0 | 4 |
| 60338 | 3/6 | 463.751.418 | 153.366.179 | 0 | 71.920.321.042 | 16 | 0 | 3 |
| 60339 | 5/6 | 461.970.599 | 0 | -369.736.121 | 71.837.350.922 | 17 | 2 | 5 |
| 60340 | 5/6 | 407.453.262 | -21.898.100 | -215.781.084 | 71.758.855.332 | 16 | 2 | 5 |
| 60341 | 2/6 | 408.524.980 | -43.504 | -193.870.726 | 71.758.783.208 | 15 | 2 | 3 |
| 60342 | 4/6 | 516.938.085 | 0 | -39.560.811 | 71.758.801.915 | 13 | 1 | 4 |
| 60343 | 5/6 | 620.449.251 | 0 | 0 | 71.861.477.126 | 15 | 2 | 5 |
| 60344 | 5/6 | 436.387.243 | 0 | -447.542.258 | 71.813.972.376 | 14 | 1 | 5 |
| 60345 | 5/6 | 524.926.690 | -175.023.432 | -266.195.830 | 71.758.800.600 | 16 | 1 | 5 |
| 60346 | 5/6 | 913.188.097 | 39.888.760 | 0 | 71.758.691.997 | 13 | 0 | 5 |
| 60347 | 5/6 | 288.532.483 | 0 | -155.739.940 | 71.758.658.436 | 13 | 1 | 5 |
| 60348 | 6/6 | 637.268.388 | 0 | -413.412.499 | 71.758.787.452 | 13 | 1 | 6 |
| 60349 | 3/6 | 757.960.729 | -130.446.640 | 1.639.110 | 71.934.965.321 | 9 | 1 | 4 |
| 60350 | 4/6 | 719.282.339 | 123.630.960 | 0 | 71.758.804.485 | 14 | 0 | 4 |
| 60351 | 5/6 | 534.732.377 | 42.986.565 | -399.664.027 | 71.758.794.676 | 14 | 2 | 6 |

### 11.3 Diagnóstico de acceso, presupuesto y generalización

| Indicador | Resultado |
|---|---:|
| Transiciones con registro | 327 |
| Transiciones nulas | 73 |
| Transiciones con denegación de U | 61 |
| Candidatos completamente evaluados | 2.286 |
| Eventos elegibles antes de deduplicación | 89.042 |
| Entradas retenidas (suma por generación) | 63.969 |
| Generaciones con pool de 512 | 46 |
| Plazas escape programadas | 327 |
| Evaluaciones escape terminales | 291 |
| Admisiones escape | 31 |
| Rechazos escape | 260 |
| Truncamientos escape | 36 |
| Inanición antes de empezar | 2 |
| Inanición durante evaluación | 34 |
| Promociones escape | 22 |
| U total de evaluación escape | 313.959.597.022 |
| U referencias compartidas iniciadas por escape | 107.685.663.226 |
| U candidato sin promoción directa | 299.383.752.819 |
| U candidatos promovidos | 14.575.844.203 |
| Promociones escape con aumento local dev/val | 12 |
| Promociones escape con aumento transfer U frente a estado previo | 2 |
| Promociones escape con pérdida transfer resueltas frente a estado previo | 3 |
| Regresiones por compresión ordinaria | 0 |
| Fallos de cierre | 0 |
| Identidades aritméticas U comprobadas | 6.820 |

El coste sin promoción directa no implica necesariamente ausencia de información o de efecto posterior; es una medida de gasto sin retorno inmediato por esa ruta. Las variaciones ex post de transferencia tras una promoción son diagnósticas, no recompensas ni una prueba causal aislada.

Motivos de escape (conteo por generación con registro):

- `escape_dev_rejected:coverage_regression`: 95.
- `escape_bridge_rejected:no_u_saving`: 73.
- `escape_bridge_rejected:coverage_regression`: 66.
- `budget_during_evaluation`: 34.
- `escape_accepted:bridge_and_total_u_gain`: 31.
- `escape_dev_rejected:occam_gate_bloat`: 18.
- `escape_val_rejected:occam_gate_bloat`: 6.
- `budget_before_start`: 2.
- `escape_val_rejected:coverage_regression`: 2.

Estados de transición: `truncated_completed`=58, `completed`=269, `campaign_exhausted`=70, `truncated_before_commit`=3.


Fracción de plazas terminales: 88.99%; fracción admitida entre terminales: 10.65%; fracción de admitidas que ganó: 70.97%.

## 12. Dictamen Gate 1

| Indicador | Umbral | Observado | Resultado |
|---|---:|---:|---|
| Transfer resueltas | ≥83/120 | 85 | PASA |
| Transfer U | ≤11.239.388.593 | 10.028.741.528 | PASA |
| Regresiones compresión | 0 | 0 | PASA |
| Fallos de cierre | 0 | 0 | PASA |
| Deriva pico→G20 | <5/20 | 3 | PASA |

### 12.1 Auditoría fría

| Semilla | Resultado | Generaciones | Chequeos semánticos | Identidades U |
|---:|---|---:|---:|---:|
| 60332 | PASA | 20 | 265733 | 347 |
| 60351 | PASA | 20 | 334467 | 329 |
| 60341 | PASA | 20 | 327017 | 342 |

**GO de Gate 1 conforme a la especificación cuantitativa y auditoría fría.** El brazo con Stitch no se ejecutó; su integración o evaluación queda como decisión explícita, separada de esta corrida. No se ha implementado Sprint 2.

## 13. Reproducibilidad y límites

El paquete contiene todos los fuentes, diff exacto, especificación y revisión, manifiestos, logs, resultados históricos conservados, resultados nuevos realmente publicados, diarios parciales si existen, análisis por semilla y script de auditoría. Los 38 controles históricos referenciados requieren el ZIP AH anterior para auditar sus trazas completas. No se han utilizado reservas piloto o confirmatorias. Los resultados son diagnósticos; aun un Gate 1 favorable no demuestra una cadena autónoma M0→M3.

Comandos: `bash diagnostics/validate_F_escape.sh`, `bash diagnostics/launch_F_escape.sh`, `python3 -B diagnostics/analyze_F_escape.py`, y, si procede, `python3 -B diagnostics/audit_capped.py results_F_escape/F_escape/<seed>/campaign.json.gz`. Consultar `README_F_ESCAPE.md`.

## 14. Interpretación crítica del cierre

F_escape supera los cinco umbrales precomprometidos y las tres auditorías frías; el dictamen independiente de las sumas parciales se conserva en `analysis_F_escape/gate1_verdict.json`. Las tres semillas frías tienen promociones de escape (1, 2 y 2 respectivamente para 60332, 60341 y 60351); se seleccionaron por los extremos del orden de semillas con promoción y la semilla restante más próxima al centro, no por el ahorro observado. La auditoría fría revisa registros y consistencia semántica sin volver a ejecutar todo el aprendizaje.

La corrección en transferencia no equivale a mayor eficiencia global del aprendizaje: el coste de aprendizaje aumenta 43.33% frente a A, 10.08% frente a H y 4.64% frente a F_bridge. Los candidatos de escape consumen 21.86% de U de aprendizaje, sin contar la referencia puente compartida por separado; 95.36% del coste candidato corresponde a intentos que no obtuvieron promoción directa. Hay 16/20 semillas con promociones de escape. Se registran 2 promociones con aumento de U en transferencia y 3 con pérdida de cobertura inmediata; no es una garantía de monotonía fuera de los bancos de admisión. La CPU acumulada registrada en las veinte campañas es 3883.476 segundos.

La conclusión causal se limita al paquete F_escape (acceso, admisión y ranking); no separa sus componentes. La población es diagnóstica, no confirmatoria. Sprint 2 queda habilitado bajo el criterio del usuario; no se ha iniciado. La integración de Stitch queda pendiente de una decisión explícita, sin atribuir al brazo actual evidencias de compresión que no ha generado.

Control posterior: 238/245 entradas de la base original idénticas; las otras siete corresponden exactamente a los siete fuentes autorizados. Cero alteraciones inesperadas y coincidencia de la identidad de fuentes congelada para la población. Véase `logs/escape_population/integrity_after.json`.
