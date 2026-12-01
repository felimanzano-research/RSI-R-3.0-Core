# RSI-R-3.0-Core — Revisión técnica de la especificación precomprometida de `F_escape`

**Fecha de referencia:** 1 de diciembre de 2026  
**Fase:** Sprint 1 (`R-2.2-F`), revisión previa a la implementación  
**Estado:** especificación viable con precisiones de ingeniería; implementación y pruebas productivas pendientes; Gate 1 no superado; Sprint 2 bloqueado.  
**Naturaleza del documento:** revisión de código y comprobación retrospectiva de datos archivados. No constituye un nuevo resultado poblacional ni una modificación del protocolo de admisión.

## 1. Resumen ejecutivo

La especificación `especificacion_precomprometida_e_implementacion_de_f_escape.md` traduce la autopsia de `F_bridge` en una intervención precomprometida: una vía alternativa, de una plaza como máximo por generación, que conserva los rechazos históricos de `HindsightFilter`, selecciona candidatos objeto rechazados exclusivamente por resolución insuficiente y permite evaluarlos con un criterio de productividad multiescala. El cambio no introduce operadores ni políticas privilegiadas, no aumenta la cuota de búsqueda y no modifica las garantías de corrección. La admisión alternativa exige conservación observacional y estructural en los bancos locales y ahorro en el puente y en el agregado de los tres bancos. La competencia final utiliza un ranking común.

La revisión confirma la viabilidad del diseño, pero identifica cuatro precisiones necesarias: (1) las clases de equivalencia CEGAR no deben utilizarse como identificadores persistentes; (2) una evaluación terminada por rechazo lógico cortocircuitado debe contar como intento, mientras que una evaluación interrumpida por U no; (3) la auditoría independiente debe incorporar explícitamente la nueva ruta, sus datos y el ranking común; (4) la telemetría debe distinguir una plaza reservada que no llegó a comenzar de una evaluación efectivamente truncada. Son precisiones de implementación, no modificaciones de los criterios de aceptación precomprometidos.

Se ha comprobado el SHA-256 del ZIP base y el manifiesto de 245 entradas de la copia de trabajo. Se han recalculado los doce contrafactuales de la autopsia: 12/12 satisfacen los requisitos locales de `dev`, 10/12 los de `val`, 12/12 los del puente y 12/12 presentan ahorro agregado. La intersección es 10/12. Los dos rechazos exactos son `60344/G14` y `60351/G12`, por inflación Occam en `val`. Esta comprobación es aritmética sobre registros existentes y no demuestra que la implementación futura los seleccione o promueva.

**Recomendación:** proceder con la implementación de `heuristic_v1` tras hacer explícitas las cuatro precisiones; mantener congelados los 60 resultados previos, la unidad U, las reservas experimentales y los criterios de Gate 1. No lanzar ninguna campaña nueva hasta que pasen todas las pruebas precomprometidas.

## 2. Fuentes, integridad y alcance de la revisión

| Evidencia | Función |
|---|---|
| `especificacion_precomprometida_e_implementacion_de_f_escape.md` | Contrato normativo de esta revisión, §§1–6. |
| `RSI_R_3_0_Core_Sprint1_F_bridge_COMPLETO.zip` | Base productiva y experimental congelada. |
| `RSI_R_3_0_Core_Sprint1_Autopsia_meta_search_F_escape_informe.md` | Diagnóstico anterior y origen de la intervención. |
| `autopsia_contrafactual.json` | Observaciones archivadas de los doce ensayos aislados. |
| `autopsia_trazas.json`, `autopsia_bridge.py` | Trazabilidad y reproducción de la autopsia. |
| `checkpoint_release/` | Copia de trabajo contrastada mediante `SHA256SUMS_F_BRIDGE.txt`. |

SHA-256 del ZIP, comprobado de nuevo y coincidente con el precompromiso:

```text
b790c71a04126eb752d1b791081a2061542d1353e971b89df639f8eb4579eeb1
```

Comprobación de manifiesto: 245 entradas, 245 correctas, 0 discrepancias. Se inspeccionaron los siguientes puntos de los fuentes (numeración correspondiente a la base congelada):

| Archivo | Puntos relevantes |
|---|---|
| `rsi_r_2/meta_cegar.py` | `intern`, líneas 70–109; asignación de `cid` con `len(self.representatives)`; `intern_bundle`, línea 209. |
| `rsi_r_2/policy.py` | `body`, `key`, `expanded_components`, `record`, líneas 144–175; `universal_signature`, línea 398. |
| `rsi_r_2/meta_search.py` | Creación del observador, líneas 560–577; filtro, 615 y ss.; planificación, 735 y ss.; evaluación, 750–925; cierre, 932 y ss.; auditoría, 1008 y ss. |
| `rsi_r_2/meta_selection.py` | `evaluation_plan` y `select_winner`. |
| `rsi_r_2/campaign.py` | `audit_generation`, línea 1713; llamada a `audit_meta_search`, 1888; `audit_campaign`, 2137. |
| `run_capped_population.py` | `state`, `run_capped`, restauración, transición nula y guardado por generación. |
| `checkpoint_manager.py` | `identity`, línea 36; validación de identidad, línea 138; `save`, línea 170. |

No se han modificado los archivos de la base ni se han ejecutado campañas o pruebas de aprendizaje nuevas durante esta revisión. Se distingue entre verificación de fuentes y datos, recomendaciones de implementación y criterios de pruebas todavía pendientes. El conjunto histórico de 60 campañas sigue siendo el único resultado poblacional disponible.

## 3. Fundamento científico y alcance de la intervención

La autopsia anterior identificó dos barreras en los cuatro linajes estudiados: 153 de 156 eventos `queue=undecided` examinados por `HindsightFilter` tras G3 fueron rechazados; los 48 eventos de coadaptación exacta examinados fueron rechazados por `insufficient_resolution`. Solo un evento de los 156 llegó a evaluarse en bancos. Los doce contrafactuales aislados superaron el criterio histórico del puente, pero ninguno superó simultáneamente las compuertas locales ordinarias. Estos resultados describen los casos seleccionados, no demuestran que toda la penalización poblacional de `F_bridge` se deba únicamente a estas dos barreras.

`F_escape` modifica la política de admisión de modificaciones: abre una oportunidad de contrastación que no requiere que una alternativa satisfaga las expectativas de los conflictos retrospectivos del incumbente, siempre que supere garantías observacionales, de parsimonia y productividad multiescala. La intervención permanece externamente diseñada. No equivale a que RSI haya descubierto por sí mismo el nuevo regularizador o la regla de selección, y no demuestra aún automejora recursiva. Su interés para Sprint 2 radica en tratar el fallo de exploración metacognitiva sin prohibir familias de expresiones.

### 3.1 Invariantes que no se renegocian

- `U = 576 * vm_steps + 373 * obs_ops + 635 * qf_lia_ops` (`F0-events-v3`). La telemetría física no sustituye a U.
- 6.500.000.000 U por generación y 72.000.000.000 U por campaña; reserva de cierre `min(250_000_000, L_eff // 10)` dentro de la cuota padre.
- `meta_limit=24`, `meta_budget=400`, `max_evals=8`, `mutation_depth=1`, `slots_e1`, `pareto_u`, puente activo, ejecución transaccional.
- `F_dom=False`, `use_stitch=False`, ninguna excepción basada en nombres de operadores o de políticas.
- No utilizar etiquetas ocultas ni `solved` de `held` o `transfer` como criterios de selección; conservar la disjunción de bancos.
- Semillas diagnósticas exclusivamente `60332–60351`. Reservas piloto `65001–65005` y confirmatorias `70001–70020` intactas.
- Modo `off`: formato, orden y contenido lógico histórico exactamente conservados; no basta con obtener iguales puntuaciones finales.

## 4. Precisión 1 — Identidad persistente y equivalencia local no son lo mismo

### Evidencia en código

`policy.py::universal_signature()` retorna una tupla de seis `class_id` de CEGAR y utiliza una arena compartida cuando se proporciona. `meta_cegar.py::intern()` asigna las clases nuevas mediante `cid = len(self.representatives)`. En `meta_search.py` se crea un nuevo `MetaCEGARObserver` y su arena en cada invocación de `evolve_policy`. Por tanto, la numeración es propia de esa arena y depende del orden de inserción y las clases ya internadas. No es un nombre global de la función representada.

Persistir `(cid_0, ..., cid_5)` en `escape_tried_sigs` podría excluir una política nunca intentada si otra arena le asigna la misma tupla, o repetir una política ya intentada si cambia su numeración. No es una hipótesis sobre una divergencia poblacional ya observada: es un riesgo deducido del contrato de asignación de identificadores.

### Decisión recomendada

Separar dos identificadores:

| Identidad | Ámbito | Uso |
|---|---|---|
| Tupla CEGAR | Arena de una generación | Deduplicación universal local de archivo, candidatos vistos y `escape_pool`. |
| Cuerpo canónico estable | Linaje / incumbente, incluidas reanudaciones | `escape_tried_sigs`, telemetría y cadena de estado. |

Utilizar la representación estructural canónica de la política, normalizada mediante las funciones existentes de serialización (listas/tuplas) y vinculada al contexto de primitivas meta. `Policy.expanded_components()` permite representar los cuerpos sin depender de nombres de ayudantes; debe comprobarse que la normalización elegida no requiera razonamiento simbólico no contabilizado ni introduzca costes cognitivos fuera del `Ledger`. Si se usa un digest de la representación, especificar la codificación, conservar el cuerpo para auditarlo y verificar colisiones de forma defensiva. No utilizar `hash()` de Python como identidad persistente.

El identificador de incumbente registrado es `Policy.key` (`record()['id']`), que ya incluye `body` y `extra_ops`. La memoria se reinicia cuando cambia ese identificador, no por una comparación superficial de los nombres de las ranuras. Las variantes equivalentes bajo CEGAR dentro del mismo pool conservan el primer `discovery_index`. Entre generaciones, una nueva representación equivalente podría no compartir cuerpo canónico; la rotación estructural no promete deduplicación universal intergeneracional. Cualquier ampliación de esa capacidad sería otro diseño y exigiría su propia contabilidad.

### Pruebas necesarias

Construir arenas con diferente orden de internado y demostrar que la identidad persistente del mismo cuerpo no cambia. Verificar que la deduplicación local conserva el primer evento, que dos cuerpos distintos no se confunden por compartir numeración CEGAR en arenas independientes y que las firmas restauradas tras un checkpoint son iguales a las previas. Mantener el modo `off` sin campos nuevos ni trabajo adicional de deduplicación cognitiva.

## 5. Precisión 2 — Terminación lógica, truncamiento y rotación

La especificación (§2.2) exige que solo se incorporen a `escape_tried_sigs` intentos completos no promovidos. §2.4 prescribe cortocircuitos en `dev` y `val`. La expresión «completamente evaluado» debe interpretarse como **veredicto de admisión definitivo según el procedimiento**, no como ejecución obligatoria de los tres bancos.

| Resultado del intento | ¿Añadir firma si no cambia el incumbente? |
|---|---|
| Rechazo definitivo en `dev` | Sí |
| Rechazo definitivo en `val` | Sí |
| Rechazo definitivo en puente o agregado | Sí |
| Admisión completa pero pierde el ranking | Sí |
| Gana selección y se materializa un nuevo incumbente | No; reiniciar toda la memoria |
| No comienza por agotamiento de U | No |
| `BudgetExhausted` durante la evaluación | No |
| Cierre transaccional fallido con estado no comprometido | No persistir una modificación de estado no comprometida; registrar el fallo. |

Esta semántica evita que el candidato de menor clave K, rechazado tempranamente, vuelva a monopolizar la plaza. No exige calcular bancos que el predicado ya ha declarado innecesarios. Cuando el pool elegible se agota, deben devolverse las ocho plazas al plan ordinario.

La actualización de la memoria debe pertenecer a la misma transición atómica que la política finalmente comprometida, no al momento intermedio en que `select_winner` propone un ganador. El runner actual conserva el estado anterior en una transición nula si falla `evolve_generation`. La memoria nueva debe respetar exactamente esa regla. Un fallo de cierre sigue bloqueando Gate 1.

## 6. Precisión 3 — Auditoría independiente y ranking común

### 6.1 Por qué la auditoría actual no basta

`audit_meta_search()` reconstruye los veredictos de `hindsight`, aplica el comparador ordinario en `dev` y `val` (líneas 1168 y 1180), verifica el puente con el comparador histórico y reconstruye el plan y ganador con `evaluation_plan` y `select_winner` (líneas 1262–1268). Además, compara los cuerpos evaluados con las disposiciones de los candidatos ordinarios. Los rechazados por `hindsight` actualmente no se incorporan a `terms`.

Una implementación que solo añadiera una evaluación alternativa en el bucle de producción generaría un registro que la auditoría histórica podría considerar inválido. El error no demostraría una incorrección del candidato, sino un desajuste entre los contratos del ejecutor y del auditor. También podría ocurrir lo contrario si se relajaran globalmente las comprobaciones: se perdería la capacidad de detectar promociones ordinarias ilegítimas.

### 6.2 Contrato de auditoría recomendado

Conservar intacta la rama histórica cuando `escape_mode='off'`. En `heuristic_v1`, reconstruir por separado la elegibilidad del pool (pureza objeto, veredicto original de `hindsight`, ausencia de diferimientos prematuros, exclusión de equivalencias y deduplicación). Registrar la evidencia suficiente para verificar la clave K y la rotación, no solamente contadores y el candidato finalmente elegido. Para auditar selección determinista es necesario reconstruir los candidatos elegibles y sus claves a partir de las disposiciones y veredictos o de una evidencia equivalente; los tres contadores agregados por sí solos no bastan.

Representar explícitamente la unión del plan ordinario y la plaza alternativa, sin falsear que el candidato de escape ha superado `HindsightFilter`. Verificar los índices del prefijo evaluado, el máximo de ocho evaluaciones, el candidato desplazado, los motivos de cortocircuito y la correspondencia entre disposiciones, registros y selección. Para los candidatos ordinarios, conservar las compuertas ordinarias, incluida la prueba de segundo orden de candidatos conjuntos. Para los candidatos de escape, recalcular el predicado específico de tres bancos; no aplicar como veto adicional las compuertas locales ordinarias.

El ranking de candidatos objeto admisibles debe minimizar exactamente:

```text
(-C_bridge, -C_val, U_dev + U_val + U_bridge, E_val, nodes, eval_index)
```

La precedencia objeto/meta alternante histórica debe permanecer intacta. Los candidatos `joint` que resulten admisibles ordinariamente siguen perteneciendo a la categoría objeto para el ranking, tal como el selector histórico distingue únicamente `meta_only` de los demás; deben conservar su ensayo meta y su criterio de no regresión. La ruta de escape no admite candidatos `joint`.

El auditor debe rechazar registros manipulados: candidatura alternativa con una ranura meta cambiada, novena evaluación, firma ya intentada, coste agregado falso, ganador incompatible con el orden, discrepancia entre veredicto reconstruido y registrado, intento truncado marcado como terminado, pérdida de memoria o reinicio sin cambio de incumbente. Los registros de los tres bancos deben contener proyecciones observacionales completas suficientes para verificar los criterios, además de las cifras agregadas. La auditoría fría será una actividad independiente de la evaluación ordinaria y su coste se informará por separado; no concede presupuesto adicional al aprendiz.

## 7. Precisión 4 — Inanición presupuestaria antes de comenzar

La reserva de la posición `min(1, len(ordinary_plan))` protege al mejor candidato ordinario y evita la posición final, pero no garantiza que quede saldo para comenzar el candidato de escape. El primer ordinario o la propia metabúsqueda pueden consumir la cuota disponible. La base actual captura `BudgetExhausted` durante la evaluación y determina el prefijo completado por `len(evaluated_logs)`. No distingue automáticamente todos los estados particulares de la nueva plaza.

Conservar los cuatro estados precomprometidos de §4 (`not_scheduled`, `completed_rejected`, `completed_accepted`, `truncated_u_budget`) y añadir un motivo subordinado o indicadores de diagnóstico que permitan distinguir:

- Pool vacío o agotado: `not_scheduled`, sin posición reservada.
- Plaza seleccionada pero no iniciada por agotamiento previo: posición registrada, motivo específico `u_budget_before_escape_start`, `u_spent_escape=0`; no marcar la firma intentada. Puede representarse como `truncated_u_budget` con indicador explícito `started=false`, sin ampliar necesariamente el enum.
- Evaluación iniciada pero incompleta: `truncated_u_budget`, `started=true`, registrar etapa y gasto real.
- Veredicto lógico definitivo: uno de los dos estados `completed_*`, incluso si existió cortocircuito.

Esta distinción es importante para diagnosticar un eventual fallo poblacional. Una tasa alta de candidatos seleccionados sin comenzar no demuestra que el escape carezca de acceso a políticas buenas, sino que la plaza no dispone efectivamente de capacidad de evaluación. No se recomienda alterar su posición, conceder combustible adicional ni modificar la reserva de cierre para solventarlo a posteriori.

## 8. Persistencia y compatibilidad — implicaciones de las precisiones

El runner `state(policy, lib, archive, corpus)` almacena política, biblioteca, archivo y corpus. Actualmente la restauración vuelve a calcular `sha(state(...))` y lo compara con el estado registrado. La identidad del diario contiene `cfg.record()`, cuotas, versión, pesos, hashes de fuentes y versión de Python. El diario SQLite añade una fila por generación con una cadena SHA-256. El nuevo modo debe integrar su memoria en esa ruta existente.

En modo activo, la firma y orden de `escape_tried_sigs` deben estar presentes en el estado inicial y en cada transición comprometida, incluyendo las nulas, y deben estar cubiertos por el hash de estado y la cadena del diario. Restaurar la tupla en lugar de reiniciarla. En modo `off`, omitir los campos nuevos de los estados y configuraciones históricas que intervienen en el hash lógico; un campo vacío añadido incondicionalmente rompería la identidad fuerte aunque no modificara el aprendizaje.

No se debe abrir un diario de `F_bridge` con la identidad de `F_escape`, ni reanudar automáticamente diarios antiguos con fuentes modificados. Los resultados completos previos se conservan como evidencia histórica, no se migran ni se reinterpretan como nuevos resultados. La identidad actual ya incorpora el registro de configuración y las huellas de código; serializar `escape_mode` cuando está activo hace inequívoca la separación de variantes. Mantener el procedimiento de publicación atómica y eliminación de checkpoint solo tras publicar los resultados definitivos.

Una prueba real de reinicio con `PYTHONHASHSEED` distinto debe comprobar tanto el digest final como las firmas elegidas en las generaciones posteriores y la igualdad de los contadores lógicos. Comparar únicamente puntuaciones finales sería insuficiente.

## 9. Recalculo retrospectivo exacto de los doce contrafactuales

Se leyó `autopsia_contrafactual.json` sin ejecutar los solucionadores. Para cada ensayo y banco se extrajeron los resúmenes `cand` y `ref`, `resource_cost.U`, `consistent`, `total_expansions`, `lost_ids`, `delta_common_dag_gates` y `delta_common_compressed_nodes`. Los criterios se aplicaron en el sentido candidato menos referencia. En los bancos locales se exige cobertura no inferior y positiva, conservación de IDs y no inflación estructural sobre tareas comunes consistentes. En puente se exige cobertura no inferior, U estrictamente menor y expansiones no superiores. En agregado se exige suma estrictamente menor.

### 9.1 Resultados individuales

Todos los valores de ΔU son unidades enteras U. Un negativo indica ahorro. `DAG/comp val` indica las diferencias de puertas DAG y nodos comprimidos sobre tareas comunes consistentes. La tabla informa los tres bancos disponibles en el contrafactual anterior incluso cuando el nuevo ejecutor debería cortocircuitar en `val`; esos costes no predicen el gasto real de la ruta.

| Semilla/G | ΔU dev | ΔU val | ΔU puente | ΔU total | DAG/comp val | Admisión retrospectiva |
|---|---:|---:|---:|---:|---:|---|
| 60339/G4 | +8.612.242 | +1.887.218 | -132.431.586 | -121.932.126 | +0/+0 | Admisible |
| 60339/G13 | +12.592.952 | +6.370.678 | -132.431.586 | -113.467.956 | +0/+0 | Admisible |
| 60339/G19 | +14.236.348 | +23.036.308 | -132.431.586 | -95.158.930 | +0/+0 | Admisible |
| 60344/G4 | -9.671.339 | +24.122.571 | -428.716.778 | -414.265.546 | +0/+0 | Admisible |
| 60344/G14 | +7.568.286 | +59.295.404 | -288.837.332 | -221.973.642 | +2/+4 | Rechazo Occam en val |
| 60344/G19 | -9.083.888 | +25.706.098 | -288.837.332 | -272.215.122 | +0/+0 | Admisible |
| 60348/G4 | +17.899.206 | +17.467.393 | -283.252.432 | -247.885.833 | +0/+0 | Admisible |
| 60348/G11 | -97.762 | +5.777.266 | -283.252.432 | -277.572.928 | +0/+0 | Admisible |
| 60348/G17 | +13.955.755 | -12.245.093 | -283.252.432 | -281.541.770 | +0/+0 | Admisible |
| 60351/G5 | +5.200.111 | +33.278.025 | -280.238.153 | -241.760.017 | +0/+0 | Admisible |
| 60351/G12 | +6.786.675 | +60.790.975 | -196.590.239 | -129.012.589 | +2/+4 | Rechazo Occam en val |
| 60351/G19 | +9.726.399 | +1.973.341 | -196.590.239 | -184.890.499 | +0/+0 | Admisible |

| Predicado | Número que cumple |
|---|---:|
| `escape_local_check(dev)` | 12/12 |
| `escape_local_check(val)` | 10/12 |
| Cobertura, U y expansiones del puente | 12/12 |
| Ahorro agregado | 12/12 |
| Intersección | **10/12** |

Los rechazos `60344/G14` y `60351/G12` tienen exactamente +2 puertas DAG y +4 nodos comprimidos en `val`. Deben registrarse como `escape_val_rejected:occam_gate_bloat`. Los otros diez cumplen todos los predicados preespecificados. Es un resultado retrospectivo de admisión, no de selección, promoción, disponibilidad de presupuesto ni productividad evolutiva futura.

### 9.2 Agregados y cautelas

| Banco | U referencia | U candidato | ΔU relativo |
|---|---:|---:|---:|
| dev | 1.336.381.312 | 1.414.106.297 | +5,82 % |
| val | 1.272.451.563 | 1.519.911.747 | +19,45 % |
| val_bridge | 7.537.853.265 | 4.610.991.138 | −38,83 % |
| Total | 10.146.686.140 | 7.545.009.182 | −25,64 % |

El total contiene los doce ensayos, incluidos los dos que el ejecutor futuro cortocircuitaría. No representa ahorro neto de aprendizaje, dado que no incluye el coste de probar candidatos no promovidos ni los efectos de desplazar una plaza ordinaria. Los pesos 1:1:1 suman U absoluto, no porcentajes por banco: al ser el puente más costoso, su contribución suele ser mayor. Se trata de la decisión precomprometida y no debe reajustarse tras observar la población.

Hay cuatro semillas y tres generaciones por semilla. Los bancos puente son fijos por semilla y las trayectorias están correlacionadas. Los doce eventos no son doce observaciones independientes; 10/12 no estima una probabilidad general de éxito de la variante. No se ha calculado significación estadística sobre esa fracción. Las semillas ya se utilizaron para diseñar la intervención, por lo que su nueva corrida será diagnóstica, no confirmatoria.

## 10. Plan de implementación por módulo (pendiente)

| Módulo | Trabajo | Invariante / criterio de aceptación |
|---|---|---|
| `tasks.py` | Añadir `escape_local_check` y `escape_3bank_comparison`. | No alterar comparadores ordinarios. Reproducir exactamente los 10/12. |
| `meta_selection.py` | Selección por K, inserción de plaza alternativa, ranking común de objeto. | Cap 8; retorno de plaza; precedencia histórica; determinismo; no prioridad por ruta. |
| `meta_search.py` | Pool a partir de rechazos reales, deduplicación, evaluación cortocircuitada, actualización de memoria y telemetría. Extender `audit_meta_search` en rama activa. | Mismo `Ledger`; sin listas de operadores; sin falsificar `hindsight`; sin alterar la ruta off. |
| `rsi.py` | Configuración validada y transporte del estado de rotación. | Comprometer memoria y política conjuntamente; reset por identidad del incumbente. |
| `campaign.py` | Propagar parámetros al auditor y comprobar continuidad entre generaciones. | Auditoría histórica sin cambios; nuevas reglas solo en modo activo. |
| `checkpoint_manager.py` | Verificar cobertura de identidad y estado nuevo por el diario. | Restauración exacta e incompatibilidad cruzada. Aprovechar la infraestructura existente; no duplicarla. |
| `run_capped_population.py` | Variante `F_escape`, estado inicial, persistencia/restauración, directorio separado. | Estado histórico de modo off idéntico; techos intactos; no modificar 60 resultados existentes. |
| `diagnostics/test_F_escape.py` | Diez casos precomprometidos y aserciones de las cuatro precisiones. | Verde antes de cualquier corrida poblacional. |

La especificación exige preservar el DAG de dependencias. Se deberá comprobar tras los cambios, sin alterar las pruebas arquitectónicas para eliminar fallos reales. Si un nuevo contrato necesitase una dependencia no prevista, documentar la discrepancia antes de ejecutar población; no asumir que la ausencia de nuevas aristas ya ha sido comprobada para código inexistente.

### 10.1 Secuencia de integración

1. Congelar el manifiesto de la base y crear directorio de trabajo separado. Registrar la interpretación de las cuatro precisiones antes de cambiar fuentes.
2. Implementar los predicados puros y los tests retrospectivos. Añadir selección y planificación puras con modo histórico intacto.
3. Integrar pool, identidad estable, contabilidad, cortocircuitos y telemetría. Verificar que la búsqueda original sigue devolviendo las mismas políticas en modo off.
4. Transportar memoria a estado transaccional, auditoría y checkpoints. Verificar las transiciones nulas y el agotamiento de campaña.
5. Ejecutar regresión completa y pruebas de equivalencia. Congelar hashes de la versión lista para población antes de utilizar nuevas semillas.
6. Ejecutar exclusivamente el brazo `F_escape` si todos los requisitos se satisfacen. No lanzar Stitch ni Sprint 2 como efecto automático de la implementación.

## 11. Matriz de verificación y puertas de aceptación

Los diez casos del §5 son obligatorios; los detalles siguientes son aserciones adicionales dentro de ellos, no sustituciones de los tests precomprometidos.

| Caso | Verificación exigida | Estado al cerrar esta revisión |
|---|---|---|
| 1 | Dos generaciones históricas `60332` en modo off; identidad lógica fuerte y digest según horizonte equivalente. | Pendiente |
| 2 | Pureza del filtro; rechazo de ranuras meta y diferimientos prematuros; deduplicación local; veredicto original intacto. | Pendiente |
| 3 | 10/12 contrafactuales mediante los nuevos predicados productivos, con dos rechazos Occam exactos. | Recalculo de datos correcto; test productivo pendiente |
| 4 | Rotación 0→1→2, reset al promover; identidades estables entre arenas; incluir rechazos cortocircuitados. | Pendiente |
| 5 | Pool agotado devuelve ocho plazas; sin duplicados. | Pendiente |
| 6 | Cortocircuito y contabilidad exacta; coste del puente de referencia compartido, sin doble cobro. | Pendiente |
| 7 | Truncamiento durante puente y antes del inicio; no penalizar firma; preservar candidato ordinario completo; cierre sin fallo. | Pendiente |
| 8 | Ranking único para candidatos objeto admisibles de ambas rutas; precedencia objeto/meta preservada. | Pendiente |
| 9 | Invariancia ante etiquetas ocultas y cambio de `PYTHONHASHSEED`. | Pendiente |
| 10 | Diario SQLite, continuidad de firmas y rechazo de identidad cruzada. | Pendiente |

Regresión obligatoria previa a población: histórica 122/122, F.0 8/8, F.1 11/11, checkpoints 5/5 y los diez casos nuevos. Los resultados anteriores de la suite no sustituyen una regresión posterior a modificaciones del núcleo. Al comparar dos generaciones con el histórico, usar el mismo prefijo lógico (no comparar el digest de un prefijo con el digest completo de 20 generaciones); registrar la proyección canónica y los campos excluidos de telemetría física. La auditoría fría debe verificar de forma independiente los nuevos contratos, incluyendo pruebas negativas de manipulación de registros.

## 12. Protocolo poblacional y decisión de Gate 1

Los 20 linajes de A, 20 de H y 20 de F ya están terminados. Se conservan en su ubicación y con sus manifiestos originales. `F_escape` constituye un brazo adicional, no reemplaza los registros de `F_bridge` y no se mezcla con la matriz de 80 campañas original. La evaluación futura será pareada por las veinte semillas diagnósticas y utilizará directorio `results_F_escape`. Los resultados de la revisión no autorizan la ejecución antes de la aceptación de la ingeniería.

Comandos del precompromiso, a ejecutar **solo cuando exista la implementación**:

```bash
python3 -B -m unittest discover -s rsi_r_2/tests
python3 -B diagnostics/test_F0.py
python3 -B diagnostics/test_F1_fast.py
python3 -B diagnostics/test_checkpoints.py
python3 -B diagnostics/test_F_escape.py

python3 -u -B run_capped_population.py \
  --out results_F_escape \
  --variants F_escape \
  --seeds $(seq 60332 60351) \
  --allow-partial-development \
  --workers 4
```

En ventanas cortas puede emplearse el diario y `--max-generations-per-job 4` en bloques de cuatro semillas, como indica el protocolo. El corte operativo no es una reducción de las veinte generaciones exigidas ni una alteración de la unidad U.

| Criterio obligatorio | Umbral | A_capped | F_bridge |
|---|---:|---:|---:|
| Transfer resueltas G20 | ≥83/120 | 84/120 | 86/120 |
| Transfer U G20 | ≤11.239.388.593 | 10.704.179.613 | 13.103.704.104 |
| Regresiones por compresión | 0 | — | 0 |
| Fallos de cierre | 0 | 0 | 0 |
| Deriva pico→G20 en transferencia | <5/20 semillas | 4/20 | 1/20 |
| Auditoría fría | 0 fallos en 3 semillas | — | Pendiente |

Informar además `held_solved`, `held_U`, `learning_U`, las comparaciones pareadas respecto a A y F, número de oportunidades de escape, intentos, admisiones, promociones, costes sin retorno y truncamientos. Deben distinguirse oportunidades sin inicio, evaluaciones abortadas por U, rechazos definitivos y admisiones no seleccionadas. La reducción de U en el puente de una política admitida no es por sí misma ahorro de U en transferencia ni ahorro de aprendizaje.

Si se superan los cinco umbrales cuantitativos, ejecutar auditoría fría sobre tres semillas según §6.3, incluyendo al menos dos con promoción de escape. Si no existen dos semillas con promoción de escape, documentar que la selección de auditoría precomprometida no puede cumplirse literalmente; no declarar satisfecho ese requisito ni cambiarlo de forma silenciosa. Tras la auditoría, tomar decisión explícita sobre `F_escape_stitch` o su encaje en memoria contextual, como establece la especificación, antes de abrir Sprint 2. Si no se superan los requisitos, mantener Sprint 2 bloqueado y no ejecutar Stitch. Diagnosticar hambre de presupuesto, de acceso o de generalización puente→transferencia antes de proponer otra intervención.

## 13. Riesgos residuales y valor científico

| Riesgo | Qué puede afirmarse ahora | Qué falta demostrar |
|---|---|---|
| Una sola plaza no explora suficientes alternativas | La rotación evita repetir firmas completadas contra un incumbente fijo. | Que la trayectoria real alcance candidatos productivos antes de cambiar de incumbente o agotar U. |
| Sesgo del puente | Doce contrafactuales muestran ahorro local en el puente. | Transferencia a bancos disjuntos y mejora poblacional real. |
| Coste de oportunidad | Se sustituye una plaza ordinaria, no se aumenta el cap. | Que el balance de aprendizaje sea favorable bajo cuotas idénticas. |
| Ranking nuevo | La selección será comparable entre rutas. | Que las promociones acumuladas no creen otro atractor local. |
| Causalidad | Comparar `F_escape` con `F_bridge` mide el efecto del paquete bajo el protocolo. | Separar efectos de acceso, admisión y ranking mediante ablaciones posteriores, si aportan valor. |
| Identidad persistente | La clase CEGAR local no sirve directamente como identidad global. | Paridad lógica real del mecanismo de firmas y persistencia. |

Esta intervención agrupa tres cambios causales: acceso alternativo, regla multiescala de admisión y ranking común. No procede afirmar que una futura mejora es atribuible exclusivamente a la eliminación del veto `hindsight` o al puente. Tampoco una falla poblacional demostraría que toda vía de escape es improductiva. Conviene evitar nuevas ablaciones hasta conocer el resultado del paquete, en consonancia con la estrategia de ingeniería mínima.

El interés para la hoja de ruta de RSI consiste en permitir que el sistema contraste alternativas que no satisfacen expectativas de su propia trayectoria. Pero el mecanismo de escape y la memoria de rotación siguen siendo diseños externos y no deben presentarse como una nueva capacidad de síntesis autónoma de regularizadores. Los criterios de productividad metacognitiva y la cadena `M0 → M1 → M2 → M3` de Fase 2.5 permanecen intactos y no demostrados.

## 14. Trazabilidad y cierre

Huellas verificadas de las evidencias utilizadas en esta revisión:

```text
0c0d84e5764d6c86070104238ad2480b20d3967a19c225b109733da1b4fd7c46  especificacion_precomprometida_e_implementacion_de_f_escape.md
b790c71a04126eb752d1b791081a2061542d1353e971b89df639f8eb4579eeb1  RSI_R_3_0_Core_Sprint1_F_bridge_COMPLETO.zip
0d431afbcfb97ae4f81aa32aee82a800eeb98d61f4475a0830f7e3b50cf3ab8b  autopsia_contrafactual.json
8efdb3ee4a05300b3e0b617229ef22eb737abd1a9c170c4966a02e476184c589  autopsia_trazas.json
bfa113418937bbe12828e7082f0d30cbf762bc453960efbca6ca32eed4530dab  autopsia_bridge.py
```

Comandos de comprobación de base (desde el directorio correspondiente):

```bash
sha256sum RSI_R_3_0_Core_Sprint1_F_bridge_COMPLETO.zip
# Desde la raíz extraída del entregable:
sha256sum -c SHA256SUMS_F_BRIDGE.txt
```

**Dictamen de revisión:** viable para implementación. Las cuatro precisiones descritas deben incorporarse sin modificar los predicados de admisión, cuotas ni criterio de éxito. El recalculo confirma 10/12 admisiones retrospectivas, no una prueba del código futuro. No se ha efectuado implementación, no se han repetido los contrafactuales mediante el ejecutor, no se han ejecutado campañas nuevas y no se ha emitido una auditoría fría. Los 60 resultados poblacionales previos permanecen congelados. Gate 1 sigue sin superar y Sprint 2 permanece bloqueado.
