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
