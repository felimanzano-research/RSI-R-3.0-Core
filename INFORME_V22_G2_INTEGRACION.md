# RSI-R-3.0-Core — Sprint 2: integración productiva V22 / G2_meta

**Fecha:** 1 de diciembre de 2026. **Base:** A.3 (449 hashes) + actualización V22 referencia compartida (77 hashes). **Protocolo:** `PROTOCOL_V22_FASE_B_CERRADO.md`. Semillas diagnósticas 60332–60351 exclusivamente para los nuevos brazos. Ninguna campaña piloto/confirmatoria iniciada. Las pruebas unitarias históricas conservan sus propios fixtures y semillas sintéticas; no son campañas poblacionales.

## 1. Alcance y estado científico

Esta entrega separa cuatro cuestiones distintas: integración de ingeniería, regresión y paridad histórica, nueva población, y causalidad externa. Un resultado favorable en las dos primeras no demuestra automejora recursiva. El control de objeto de Gate 2-Obj sigue no satisfecho según A.3; no se reinterpreta como aprobado por la nueva línea de investigación. Gate 1 se mantiene como antecedente. Gate 2-Meta requiere todos sus criterios originales: población completa, no inferioridad, adquisición real en al menos tres semillas, ventaja causal externa estricta, integridad y auditoría 3+3. La cadena M0→M3 no se abre sin ese veredicto.

### Invariantes de ejecución

- Tarifa `F0-events-v3`: U = 576·vm_steps + 373·obs_ops + 635·qf_lia_ops. También se conservan obj_exp y meta_exp como contadores lógicos de diagnóstico, sin peso adicional en U.
- Límites de población 6.500.000.000 U por generación y 72.000.000.000 U por campaña. Reserva histórica de cierre `min(250_000_000, limit // 10)`. No se añade crédito al Ledger padre.
- Misma base F_escape, sin Stitch objeto, con `pareto_u`, `val_bridge`, `slots_e1`, selección por lotes y escape `heuristic_v1`.
- La referencia y el candidato de un ensayo real reciben el mismo techo de aprendizaje (300 M U) y puente (205 M U); referencia inicial compartida con techo de 190 M U. El techo conjunto es 1.200 M U. Evaluaciones no terminadas no son promociones. El coste real gastado se registra, no se imputa el máximo por el mero hecho de reservarlo.
- Se preserva la separación entre la provisión exógena de bancos y el aprendizaje. La exclusión de tablas de verdad se efectúa únicamente en el provisionador; el aprendiz recibe las tareas interiores y observaciones, no los holdouts exteriores ni sus etiquetas.
- `F_bridge` y `F_escape` no serializan los campos nuevos de configuración. No se ha recalculado una campaña histórica para sustituir sus resultados.

## 2. Reconstrucción de la base y cambios exactos

Se reconstruyó el árbol mediante superposición de `...G2_A_microcierre_COMPLETO.zip`, `...G2_A3_fuentes_y_evidencias.zip` y `...V22_referencia_compartida.zip`, en ese orden. Los 449 hashes de A.3 fueron verificados antes de aplicar V22 y los 77 de V22 después. Los manifiestos se solapan: 463 rutas únicas, no 526 archivos independientes. La comprobación posterior registra 442 archivos idénticos y 21 modificaciones de fuentes/test previstas; cero cambios inesperados. Véase `logs/V22_integration/frozen_base_comparison.json`.

| Archivo | Cambio principal |
|---|---|
| `rsi_r_2/productivity_assay.py` | Cierre transitivo ejecutable, composición sin inlining, condición de compartición, fallback presupuestado, auditoría fail-closed |
| `rsi_r_2/task_families.py` | Provisionador `provision_g2_inner_banks`, sal por semilla y generación |
| `rsi_r_2/meta_selection.py` | Ranking específico para meta-only real, alternancia histórica preservada |
| `rsi_r_2/meta_search.py` | Ruta `real_v1`, guards, freeze estricto, raíces meta de profundidad 2, telemetría y auditoría de candidatos |
| `rsi_r_2/rsi.py` | Configuración optativa, adquisición independiente de mabs, cierre transaccional, conexión a evolve_generation |
| `rsi_r_2/campaign.py` | Auditoría de nuevas ramas, continuidad de mecanismos y catálogo, reconstrucción de bancos y selección |
| `checkpoint_manager.py` | Identidad G2 específica sin campos nuevos en modo histórico |
| `run_capped_population.py` | Dos variantes, reinicio de rotación tras cambio de biblioteca, certificado de regresión obligatorio |

Se modifican 13 tests históricos solo en sus expectativas explícitas de imports locales, incorporando `contextual_memory`, `productivity_assay` y la dependencia `productivity_assay→stitch` que había introducido A.2. No se eliminan asserts de higiene, aislamiento, ausencia de dependencias externas ni DAG. Los resultados históricos continúan intactos. Se añaden `diagnostics/test_G2_meta_components.py`, `diagnostics/test_G2_meta_integration.py`, `diagnostics/validate_G2_phaseC.py` y postprocesadores. El parche unificado `DIFF_V22_TO_G2_INTEGRATION.patch` permite revisar las diferencias de la instantánea B/C contra la última versión de cada archivo de los tres ZIP base. El fichero `source_changes.json` da hashes previos/nuevos de dicha instantánea. Los postprocesadores posteriores al cierre B/C se identifican por sus hashes en `postprocessing_final_sources.json`; no alteran fuentes productivos ni tests certificados. El DAG productivo pasa de 27 módulos/104 aristas a 27/107, sin dependencia externa: las tres nuevas aristas son `meta_search→productivity_assay`, `rsi→productivity_assay`, `campaign→productivity_assay`. No hay arista de retorno desde `productivity_assay` hacia `meta_search`; el aprendiz real se inyecta como función.

## 3. Contrato del microensayo real

### 3.1 Composición y referencia inicial

`executable_meta_closure` visita las llamadas presentes en las ranuras y sus definiciones transitivas. `compose_mechanism_executable` conserva las tres ranuras objeto del snapshot y las tres meta del mecanismo, y liga las definiciones ejecutables de la biblioteca. Rechaza una biblioteca con nombres coincidentes y cuerpos incompatibles; no sustituye una llamada `mabs_k` por su expansión. Es indispensable para medir su coste real en VM y búsquedas. El evaluador interior usa una biblioteca objeto idéntica (modo global, adquisición objeto desactivada); por ello el contexto de activación objeto no cambia entre ramas. No se introduce una activación contextual nueva en G2_meta.

`shareable_object_reference` exige igualdad de las tres ranuras objeto, las primitivas objeto y el cierre de definiciones invocado por las ranuras objeto. No exige igualdad de todo el catálogo meta si la macro adicional no forma parte de dicho cierre. Las observaciones de dev/val se comparten solo si la condición se cumple. Se carga su coste íntegro una vez. Para las dos ramas se copian las observaciones y se actualizan metadatos de política/biblioteca; no se atribuyen al candidato resultados calculados por una función objeto diferente. Si las condiciones de compartición fallan, se realizan dos evaluaciones bajo **el mismo** techo compartido de 190 M U, no 190 M por rama. Si no caben, se cierra el ensayo sin abrir los aprendizajes. Esta interpretación conservadora del fallback conserva el máximo de 1.200 M U.

### 3.2 Bancos y cuotas

Cada generación usa sal `g2_meta_inner_v1:{seed}:{generation}`, dos tareas dev de anchura 3, dos val de anchura 3 y dos puente de anchura 4. El provisionador reconstruye los cinco bancos exteriores canónicos y excluye sus IDs y tablas; además excluye solapamientos entre los tres interiores. Como F_escape/F_bridge exigen bancos exteriores canónicos, la integración rechaza bancos exteriores personalizados en este modo en vez de asumir su equivalencia.

El régimen interior permanece congelado: task_budget=150, bridge_budget=350, anytime_refine_budget=40, mutation_depth=2, meta_budget=20, meta_limit=24, max_evals=2. Cada rama aprende únicamente cambios objeto; el mecanismo que se contrasta permanece fijo. `SubLedger` carga todos los eventos de los subensayos al Ledger padre, incluyendo ensayos rechazados y truncados. Una denegación del padre propaga agotamiento a la transacción exterior; una denegación de un subtecho no concede crédito ni marca falsamente el padre como agotado.

### 3.3 Veredicto y abstención

Se exige exactamente dos ramas completas, observación puente positiva en las dos, ningún truncamiento y cobertura no inferior. A igualdad de cobertura, el candidato debe tener U estrictamente menor. Si la cobertura aumenta, U no puede aumentar. Un empate se rechaza (`real_v1:no_strict_gain`); cobertura nula, `real_v1:uninformative`; ensayo parcial, `real_v1:incomplete`. La selección final de meta-only ordena por `(-C_bridge, delta_U_bridge, U_bridge, policy_nodes, eval_index)`. Se conserva la alternancia objeto/meta y el ranking de tres bancos de F_escape para objeto/joint.

Guardias previas: cobertura dev del incumbente nula devuelve `real_v1:skipped_zero_dev_coverage` con coste del ensayo cero, no coste cero de toda la generación; mutación exclusiva de `library` con adquisición objeto apagada devuelve `real_v1:inactive_library_slot`, también a coste cero del ensayo. La metamodificación conjunta debe superar además los filtros de objeto (dev/val/bridge); no se sustituye su prueba objeto por el ensayo meta.

### 3.4 Profundidad, congelación y Stitch meta

El brazo G2_meta añade raíces dirigidas a ranuras meta con agujeros a profundidad 2 dentro de la frontera existente; no eleva `meta_limit=24` ni `max_evals=8` del lote exterior. La política no se promueve por mera equivalencia sintáctica: se rechaza un cambio de representación meta no certificado cuando el delta semántico no es meta, para que una mutación aparente de objeto no introduzca una ranura meta sin ensayo. G2_frozen_meta veta antes de evaluación todo cambio de componentes meta, incluidas mutaciones conjuntas, y no admite biblioteca meta. Configuración de las variantes:

| Campo | G2_meta | G2_frozen_meta |
|---|---|---|
| second_order_mode | real_v1 | legacy (sin evaluación meta por freeze) |
| freeze_meta | false | true |
| meta_stitch_mode | mabs_real_v1 | off |
| preserve_policy_occurrences | true | false |
| meta_mutation_depth | 2 | 1 |
| use_stitch | false | false |

`guarded_meta_stitch_step` es independiente de `use_stitch`. Extrae de `policy_archive` preservando ocurrencias entre ranuras. No utiliza los fixtures de productividad como criterio. Hasta dos candidatos se enumeran, se toma la primera incorporación no redundante (máximo una por generación), se certifica, se construye una biblioteca provisional y se reescriben únicamente ranuras meta; se comprueba equivalencia universal. Su admisión exige el mismo `real_v1_verdict` contra la biblioteca anterior. No se admiten primitivas de tarea. Un ensayo rechazado revierte la biblioteca; agotamiento exterior utiliza el checkpoint previo al paso de biblioteca y conserva el resultado de metabúsqueda ya certificado. El límite de un ensayo de adquisición por generación evita transformar Stitch meta en un mecanismo de búsqueda sin cota. Una biblioteca adquirida sin reducción de nodos del cuerpo puede no aparecer como `library_compressed` en el linaje histórico; por tanto la población se analiza también mediante `admitted_meta` y la evidencia `real_v1_assay`, no solo mediante `promotion_kind`.

## 4. Auditoría y persistencia

La auditoría de generación recompone los bancos interiores por semilla y generación, valida su identidad, las políticas ejecutables de ambas ramas, la biblioteca, la integridad de las observaciones y los límites. Comprueba los cinco contadores lógicos más U en cada subcuenta y que la suma de las subcuentas coincide con el coste exterior. Recalcula el veredicto y el ranking. Las mutaciones congeladas y las promociones por ensayo incompleto son rechazadas. Las rutas históricas mantienen su esquema.

La auditoría fría reconstruye observaciones y consistencia lógica de registros; no equivale a repetir la búsqueda completa ni a reproducir cada instrucción del VM. La validación adicional de checkpoints compara la huella lógica y digest semántico de una campaña corta ejecutada de una vez con su reconstrucción en procesos independientes. Se prueban distintas semillas de hash de Python, y el diario de G2 no se puede reanudar como F_escape ni como el brazo congelado. La identidad incluye fuentes, parámetros, cinco campos G2, versión de Python, límites, tarifa y hashes.

La reserva de cierre y el diario SQLite continúan operando por generación. Los registros parciales se conservan; solo una campaña publicada con 20 transiciones y resumen coherente entra en el agregado científico. El certificado `logs/V22_integration/phaseC_pass.json` vincula los fuentes y tests a las diez invocaciones consecutivas que han salido 0. Si falta o su identidad no coincide, el lanzador G2 falla antes de crear trabajos; se ensayó este caso en `launch_blocked.log`. El certificado no es una firma externa de confianza: es un mecanismo operativo reproducible para evitar ejecutar inadvertidamente una versión no validada.

## 5. Experimentos dirigidos reales (no población)

### 5.1 Preservación de una macro certificada

Partimos del resolutor real F_escape/60332/G20 y una `mabs_0` construida para una prueba dirigida, con llamada conservada en `meta_queue`. El registro `macro_assay.json` contiene las políticas ejecutables y las dos ramas. Ambas completan aprendizaje y puente, con 2/2 consistentes y 77.422.750 U en puente. El gasto total es 616.301.945 U. La candidata conserva su macro sin inlining. El empate da rechazo correcto, no una adquisición autónoma. La referencia compartida se verifica también contra una biblioteca con definiciones incompatibles, que no puede compartir observaciones.

### 5.2 Ruta integrada de selección

`real_route.json`: raíz meta-only dirigida sobre una instantánea evolucionada; la vía real ejecuta un ensayo completo y registra `second_order_assay=None`, sin fixtures. Gasto 563.651.720 U y resultado sin ganancia estricta; la auditoría dirigida obtuvo 3.467 comprobaciones. Se forzaron también raíces meta-only y joint en el modo congelado, que fueron vetadas antes de evaluación.

`evolved_generation.json`: una generación real aislada de presupuesto normal desde una instantánea histórica evolucionada F_escape/60332/G20 (no campaña nueva, generación diagnóstica 19). Gasto 5.741.966.359 U, ocho candidatos exteriores; dos meta-only omitidos por library inactiva, dos ensayos reales completos rechazados sin ganancia estricta (580.102.600 U cada uno), cuatro candidatos objeto rechazados. El paso meta Stitch no encontró candidato. La auditoría independiente hizo 29.245 comprobaciones. Se ejercita la ruta de control completa, no se afirma que la trayectoria de una población vaya a repetirse desde ese estado.

### 5.3 Adquisición meta independiente de objeto

`meta_stitch_directed.json`: se construye deliberadamente una expresión meta repetida sobre las ranuras meta de un resolutor real; no es una abstracción aprendida por una población. Extracción de dos propuestas, certificación y prueba de biblioteca candidata. Coste de descubrimiento/certificación/ensayo 779.246.957 U; ensayo 665.171.036 U; truncamiento interior y rechazo, biblioteca final idéntica, auditoría del ensayo 933 comprobaciones. `meta_stitch_generation.json` repite la prueba a través de `evolve_generation` y la auditoría de generación completa: coste 902.882.624 U, ensayo 670.505.457 U, 2 propuestas, cero adquisiciones, 3.862 comprobaciones. No se confunde una extracción estructural con productividad causal.

## 6. Regresión integral Fase C

El primer intento fue detenido al detectar expectativas de import obsoletas de la fase anterior. Se conserva el log parcial en `phaseC_attempt1`. Se actualizaron únicamente las expectativas de aristas y se ejecutaron 31 tests de arquitectura dirigidos, todos en verde. La siguiente corrida completa y continua usó la versión congelada sin cambiar fuentes/tests durante la validación.

| Suite | Tests | Resultado | Tiempo de invocación (s) |
|---|---:|---|---:|
| Histórica | 122 | 122/122 | 301,152 |
| F.0 | 8 | 8/8 | 2,849 |
| F.1 | 11 | 11/11 | 7,463 |
| Checkpoints | 5 | 5/5 | 18,104 |
| F_escape | 10 | 10/10 | 97,779 |
| G2 A.3 | 7 | 7/7 | 5,090 |
| V22 compartida | 7 | 7/7 | 0,897 |
| G2 integración | 9 | 9/9 | 19,289 |
| Reproducción off F_bridge | — | exacta | 22,972 |
| Reproducción off F_escape | — | exacta | 22,076 |
| **Total** | **179** | **179/179, 2 paridades** | **497,671** |

La suite nueva comprende seis contratos dirigidos más tres pruebas de integración: configuración y campaña real corta con `audit_campaign`, auditoría de generación y tres manipulaciones rechazadas (completitud falsa, sobrecuota, promoción falsa), checkpoints con dos procesos y verificación de identidad entre variantes. El ensayo macro y el ranking se prueban sin fixtures de promoción. Las pruebas de paridad histórica (semilla 60332 G0) reproducen exactamente estos costes/digests:

- F_bridge: 6.257.793.564 U, `3d5ed07acf13a15e9f29939fc93cf664f95b846723d312f6943704827789a970`.
- F_escape: 6.257.793.605 U, `e5800bcb925781ace2824c2717e7dc2914e4e4cbd879bf457694025386686c0c`.

La regresión histórica reescribe un archivo diagnóstico antiguo `logs/escape_validation/real_boundary_60339_G4_final.json`. Se preservó el resultado de repetición como `real_boundary_60339_G4_retest.json` y se restauró el original byte a byte; los hashes de referencia se verificaron de nuevo. Los tiempos físicos no intervienen en el veredicto. Los archivos `phaseC/01.log`–`10.log`, `phaseC_driver.log` y el certificado constituyen evidencia de la corrida continua.

## 7. Una limitación estructural de los trasplantes externos, detectada antes de la población

La distribución modular de anchura 3 no es el espacio completo de las 256 funciones booleanas de tres variables; el catálogo implementado a profundidad 3 contiene **40 tablas de verdad distintas**. A anchura 4 contiene 160. El diagnóstico `check_transplant_disjointness.py` provisiona, sin ejecutar aprendizaje, los bancos exteriores y todos los interiores programados para las 20 generaciones de cada semilla. Luego intenta generar tres tareas dev y tres val nuevas a anchura 3, excluyendo todas las tablas del calendario de aprendizaje, selección y holdouts. Resultado: **20/20 semillas agotan las 40 tablas de anchura 3**. Los bancos puente de seis tareas w=4 todavía se pueden aprovisionar en las 20 semillas. Véase `transplant_bank_support.json`.

Este diagnóstico excluye conservadoramente también bancos programados que quizá no lleguen a evaluarse si una campaña agota la cuota; no afirma que cada tabla se haya visitado en un episodio efectivamente ejecutado. El resultado sí demuestra que no puede precomprometerse, en la distribución actual, un nuevo banco w=3 semánticamente disjunto de *todo el calendario* de 20 generaciones sin cambiar el diseño. IDs nuevos con tablas ya vistas no satisfacen esa disjunción fuerte. El protocolo cerrado exige disjunción interior por generación y conserva el trasplante externo; la interpretación de disjunción fuerte del trasplante sigue la especificación anterior. No se relaja en silencio. El postprocesador `postprocessing_G2/transplant_G2_meta.py` devuelve `NOT_EVALUABLE_BANK_SUPPORT` si esa precondición falla, y tampoco expande las llamadas mabs para resolver colisiones de namespace. Está fuera del árbol de tests validado y aún no ejecuta un trasplante de un mecanismo realmente adquirido; se ha probado su rechazo de provisión. No se puede inferir ausencia de ventaja meta de un trasplante no ejecutable.

Alternativas para una enmienda **explícita, antes de examinar un nuevo resultado causal**: reservar funciones completas para trasplantes modificando el calendario de todos los brazos (costoso; rompe comparabilidad con el histórico), ampliar el catálogo de funciones manteniendo anchura y contratos con pruebas de identificabilidad, o precomprometer entrenamiento externo sobre tareas observacionales nuevas de funciones repetidas pero un puente semánticamente nuevo y declarar que el contraste prueba generalización observacional/escala, no novedad de todas las funciones de aprendizaje. Cambiar anchuras (por ejemplo, aprendizaje w=4) cambia también las condiciones del contraste y requeriría preflight de presupuesto. Ninguna alternativa se ha activado en esta versión. Los dos brazos poblacionales se pueden ejecutar sin alterar los bancos congelados; los criterios 1 y 2 siguen siendo informativos. El criterio 3 no debe darse por superado hasta disponer de una comparación causal realmente ejecutada y válida.

## 8. Reproducción

Desde el directorio raíz del ZIP consolidado, con Python 3 (stdlib, assertions activas):

```bash
sha256sum -c SHA256SUMS_G2_V22_INTEGRATION.txt
python3 -B diagnostics/validate_G2_phaseC.py
python3 -B run_capped_population.py --out results_G2_meta \
  --variants G2_meta G2_frozen_meta --seeds $(seq 60332 60351) \
  --allow-partial-development --workers 4
python3 -B postprocessing_G2/status_G2_meta.py
python3 -B postprocessing_G2/summarize_G2_meta.py --out gate2_meta_partial.json
```

El parámetro `--max-generations-per-job 4` permite terminar de forma ordenada en ventanas acotadas. El certificado debe regenerarse si cambia cualquier fuente/test o versión de Python ligada a la identidad. Los postprocesadores se separan de los tests y no alteran las decisiones de aprendizaje. Para una auditoría fría de campañas G2 completas usar `python3 -B diagnostics/audit_capped.py <ruta/campaign.json.gz>`; se preseleccionan 60332, 60341 y 60351 en ambos brazos por posición en el intervalo, antes de resultados de población. Para análisis de efectos de mecanismos, se exigen además trasplantes sobre las semillas con promociones reales, una vez resuelta la precondición de bancos y validado el ejecutable.

## 9. Población y estado de Gate 2-Meta

La población se ejecutó sobre los fuentes certificados en Fase C, con cuatro trabajadores y SQLite. Se publicaron **40/40 campañas y 800/800 transiciones**. Cada archivo se contrastó con su SHA, digest lógico, configuración, límites y continuidad (`postprocessing_G2/run_final_analysis.py`). Las transiciones nulas se conservan explícitamente. Ninguna campaña piloto/confirmatoria fue iniciada.

### 9.1 Resultados G20

| Magnitud | F_escape histórico | G2_meta | G2_frozen_meta |
|---|---:|---:|---:|
| Transfer resueltas | 85 | 86 | 86 |
| Transfer U | 10.028.741.528 | 9.317.733.685 | 9.283.055.484 |
| Held resueltas | 8 | 8 | 8 |
| Held U | 2.335.073.491 | 2.380.237.078 | 2.394.263.032 |
| Learning U | — | 1.435.793.395.981 | 1.422.336.552.443 |
| Semillas con promoción meta real | — | 0 | 0 |
| Cambios meta reales | — | 0 | 0 |
| Fallos de cierre | 0 | 0 | 0 |
| Transiciones no nulas | — | 301 | 357 |

G2_meta frente a A_capped: coste transfer -12,95 %; frente a H_capped -29,74 %; frente a F_escape -7,09 %; frente a congelado +0,37 %. Las comparaciones de coste son agregados pareados sobre las mismas 20 semillas, no inferencia confirmatoria.

| Semilla | G2_meta resueltas | G2_meta transfer U | Frozen resueltas | Frozen transfer U | ΔU (meta − frozen) | F_escape resueltas / U |
|---:|---:|---:|---:|---:|---:|---:|
| 60332 | 4 | 256.986.840 | 4 | 256.986.840 | 0 | 4 / 256.986.840 |
| 60333 | 4 | 453.545.462 | 4 | 453.545.462 | 0 | 4 / 453.545.462 |
| 60334 | 2 | 296.988.643 | 2 | 296.988.643 | 0 | 2 / 296.988.643 |
| 60335 | 4 | 395.526.136 | 4 | 395.526.136 | 0 | 4 / 395.526.136 |
| 60336 | 5 | 420.510.663 | 5 | 427.581.648 | -7.070.985 | 5 / 420.510.663 |
| 60337 | 4 | 329.046.480 | 4 | 329.046.480 | 0 | 4 / 513.817.843 |
| 60338 | 3 | 310.085.796 | 3 | 310.385.239 | -299.443 | 3 / 463.751.418 |
| 60339 | 5 | 461.970.599 | 5 | 461.970.599 | 0 | 5 / 461.970.599 |
| 60340 | 5 | 407.453.262 | 5 | 407.453.262 | 0 | 5 / 407.453.262 |
| 60341 | 2 | 408.524.980 | 2 | 408.568.484 | -43.504 | 2 / 408.524.980 |
| 60342 | 4 | 516.938.085 | 4 | 516.938.085 | 0 | 4 / 516.938.085 |
| 60343 | 5 | 663.710.123 | 5 | 663.710.123 | 0 | 5 / 620.449.251 |
| 60344 | 5 | 436.387.243 | 5 | 436.387.243 | 0 | 5 / 436.387.243 |
| 60345 | 5 | 508.386.487 | 5 | 524.926.690 | -16.540.203 | 5 / 524.926.690 |
| 60346 | 5 | 639.166.640 | 5 | 639.166.640 | 0 | 5 / 913.188.097 |
| 60347 | 5 | 288.532.483 | 5 | 288.532.483 | 0 | 5 / 288.532.483 |
| 60348 | 6 | 637.268.388 | 6 | 637.268.388 | 0 | 6 / 637.268.388 |
| 60349 | 4 | 756.321.619 | 3 | 740.675.848 | 15.645.771 | 3 / 757.960.729 |
| 60350 | 4 | 595.651.379 | 4 | 595.651.379 | 0 | 4 / 719.282.339 |
| 60351 | 5 | 534.732.377 | 6 | 491.745.812 | 42.986.565 | 5 / 534.732.377 |

Comparación pareada: coste de G2_meta menor/igual/mayor en 4/14/2 semillas, mediana de la diferencia 0 U. Cobertura mayor/igual/menor en 1/18/1 semillas. No se atribuye la diferencia al mecanismo aprendido: **no se adquirió ninguno**. El brazo activo también cambia las raíces, la asignación del plan y el coste de evaluación; eso impide interpretarlo como un trasplante causal de un mecanismo.

### 9.2 Autopsia de los microensayos reales

| Indicador | Recuento |
|---|---:|
| Registros exteriores real_v1 | 924 |
| Saltados por library inactiva | 392 |
| Ensayos iniciados (ambas ramas) | 532 |
| Ensayos completos | 526 |
| Informativos según veredicto congelado | 526 |
| Incompletos | 6 |
| Rechazados por falta de ganancia estricta | 526 |
| Promociones | 0 |
| Mismo AST objeto final (completos) | 526 |
| Igual cobertura y U puente (completos) | 526 |
| Cambios en learning U (iniciados) | 329 |
| Menor learning U del candidato (iniciados) | 61 |
| Mayor learning U del candidato (iniciados) | 268 |
| Igual learning U del candidato (iniciados) | 203 |
| Coste total real_v1 U | 229.787.387.544 |

El coste de todos los ensayos es 16,00 % del aprendizaje de G2_meta; incluye costes de referencia compartida y ambas ramas, no se vuelve a cargar. No se contabiliza un salto de coste cero como ensayo completo. Los seis truncamientos internos se producen en el puente de ambas ramas. No hay denegaciones interiores de aprendizaje en los 532 iniciados.

| Ranura(s) meta | Registros | Completos | Ganancia estricta |
|---|---:|---:|---:|
| 3 | 392 | 0 | 0 |
| 4 | 269 | 265 | 0 |
| 4,5 | 22 | 22 | 0 |
| 5 | 241 | 239 | 0 |

En el microensayo completo, **"informativo" solo significa puente positivo y ausencia de truncamiento**, no que la intervención haya conseguido evaluar un candidato objeto. Los recuentos de pares de candidatos objeto efectivamente evaluados son:

| (Referencia, candidato) | Ensayos completos |
|---|---:|
| 0,0 | 412 |
| 0,1 | 6 |
| 1,0 | 2 |
| 1,1 | 106 |

Los 412 pares (0,0) representan el 78,33 % de los ensayos completos. Ninguna de las 1.064 ramas iniciadas produjo una promoción interior. Cada rama consumió exactamente 20 expansiones meta: el tope de búsqueda interior, aun cuando le sobraba U en el SubLedger de aprendizaje. Solo 108 ramas de referencia y 112 ramas de candidato completas evaluaron un candidato objeto. Ninguna evaluó dos. Las 526 parejas completas son empates de resultado, no evidencia suficiente de falta de expresividad. El veredicto actual no recompensa una reducción del coste de aprendizaje si el resolutor final y su puente no cambian. Entre las 532 parejas iniciadas el candidato ahorró coste interior en 61, lo aumentó en 268 y lo mantuvo en 203; el balance agregado de ahorro interior fue negativo, −1.458.322.635 U. No se debe promover retrospectivamente ninguno ni afirmar que esos ahorros aislados generalizan.

### 9.3 Acceso, variedad y adquisición mabs

Los recuentos de filtro son eventos de búsqueda, no clases semánticas distintas; las diferencias sintácticas de ranura no equivalen a clases CEGAR. El análisis completo se conserva en `access_full.json`.

| Brazo / clase sintáctica | Eventos filtro | Pasaron | Disposiciones evaluadas | Representaciones meta evaluadas distintas |
|---|---:|---:|---:|---:|
| G2_meta / active_meta_only_syntax | 1.431 | 1.431 | 532 | 7 |
| G2_meta / joint_syntax | 3.016 | 0 | 0 | 0 |
| G2_meta / library_only_syntax | 875 | 875 | 392 | 0 |
| G2_meta / object_only_syntax | 147.096 | 2.053 | 891 | 0 |
| G2_frozen_meta / active_meta_only_syntax | 95.160 | 0 | 0 | 0 |
| G2_frozen_meta / joint_syntax | 718 | 0 | 0 | 0 |
| G2_frozen_meta / library_only_syntax | 27.081 | 0 | 0 | 0 |
| G2_frozen_meta / object_only_syntax | 28.121 | 1.019 | 858 | 0 |

Los conteos de variedad no garantizan diferencia funcional sobre los bancos interiores. Por semilla, las representaciones meta de registros ensayados distintas varían entre 6 y 10; las completas, entre 4 y 7.

La adquisición meta Stitch fue invocada en las 301 transiciones no nulas de G2_meta. 233 devolvieron `meta_stitch:no_candidate`; 68 se revirtieron por presupuesto exterior (`u_budget:library_rollback`). En las trazas publicadas no se propuso ninguna `mabs_k` ni se admitió ninguna. Los dos candidatos de la prueba dirigida de Fase B no pertenecen a la población. La extracción todavía no encuentra ocurrencias admisibles en el archivo poblacional; los rollbacks no permiten concluir si la extracción habría encontrado algo sin truncamiento.

### 9.4 Auditoría fría y trasplante

| Brazo | Semilla | Exit | Checks semánticos | Identidades de coste | Veredicto |
|---|---:|---:|---:|---:|---|
| G2_meta | 60332 | 0 | 241.238 | 497 | PASS |
| G2_meta | 60341 | 0 | 253.329 | 582 | PASS |
| G2_meta | 60351 | 0 | 312.582 | 639 | PASS |
| G2_frozen_meta | 60332 | 0 | 252.796 | 373 | PASS |
| G2_frozen_meta | 60341 | 0 | 265.810 | 369 | PASS |
| G2_frozen_meta | 60351 | 0 | 306.029 | 395 | PASS |

La auditoría se ejecutó sobre las seis semillas preseleccionadas, no sobre una selección retrospectiva por rendimiento. Total: 6/6, 1.631.784 checks semánticos y 2.855 identidades de coste. No implica replay total del aprendizaje interior.

Trasplante causal: **no evaluable, cero semillas elegibles**. No se ejecutó ningún AA/AE/EA/EE fingiendo un mecanismo adquirido. La limitación adicional de soporte de bancos w=3 descrita en §7 debe resolverse antes de un futuro trasplante con disjunción fuerte. No es el motivo por el que la adquisición real resultó cero.

### 9.5 Dictamen del Gate 2-Meta

| Criterio | Resultado | Estado |
|---|---|---|
| 1. No-inferioridad | 86/120; 9.317.733.685 U | PASS |
| 2. Adquisición | 0/20 semillas (mínimo 3) | FAIL |
| 3. Ventaja causal en trasplante | 0 mecanismos adquiridos; no ejecutado | NO EVALUABLE |
| 4. Integridad | fallos cierre 0; mutaciones meta congelado 0; auditoría 6/6 | PASS |

**Gate 2-Meta = NO-GO. Gate 2-Obj = NO SATISFECHO. Sprint 3 / Fase 2.5 no se abre.** No se ha modificado el protocolo, ni se ha probado imposibilidad general de RSI o de la expresividad del sustrato.

### 9.6 Siguiente diagnóstico discriminante (propuesta, no ejecutado)

El problema observado es más específico que una insuficiencia genérica de representación: el ensayo interior dispone de una expansión máxima de 20 y, en la población, la gran mayoría de parejas no evalúa ninguna modificación objeto. El primer paso razonable sería precomprometer un contraste diagnóstico de accesibilidad interior sobre estados ya archivados, con reparto idéntico de U entre mecanismos y bancos aislados. Medir candidatos alcanzados, evaluados, promociones objeto, coste de aprendizaje y cobertura/puente. Comparar un control con 20 expansiones con un régimen de exploración efectiva bajo el mismo techo U; contabilizar explícitamente el coste de recuperar el estado. No cambiar `real_v1` a posteriori ni repetir población antes de mostrar que el microensayo es sensible a mecanismos distintos. El resultado actual no autoriza sustituir la ganancia estricta puente por ahorro de metacómputo; ese cambio sería una enmienda separada. Investigar además si la falta de candidatos mabs refleja ausencia de patrones útiles en un archivo sin evolución meta o el extractor y las restricciones de admisión, sin declarar todavía que el límite es de 12 rasgos.

### 9.7 Evidencias y reproducción del análisis poblacional

Los registros primarios están en `results_G2_meta/G2_meta/` y `results_G2_meta/G2_frozen_meta/`. Los resultados derivados están en `logs/V22_integration/`: `population_full.json`, `sensitivity_full.json`, `inner_outcomes.json`, `access_full.json`, `gate2_meta_final.json`, seis `cold_*.json` y sus respectivos estados de salida. Los scripts de postprocesamiento son de solo lectura y no intervienen en el certificado ni en el aprendizaje. Los resultados históricos contenidos en A.3/V22 se preservan; los manifiestos antiguos son manifiestos de esas versiones, no del árbol de fuentes actualizado. Utilizar el manifiesto consolidado nuevo para verificar el paquete final.

