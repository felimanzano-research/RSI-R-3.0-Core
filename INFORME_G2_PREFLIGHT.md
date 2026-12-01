# RSI-R-3.0-Core — Sprint 2 (R-2.2-G): preflight de ingeniería y experimentación

**Fecha:** 1 de diciembre de 2026. **Estado:** primera implementación experimental verificable de los componentes G2, no integración poblacional ni Gate 2. Sprint 1 conserva su dictamen GO histórico. **No se ha abierto Sprint 3.**

## 1. Base, alcance y disciplina experimental

Base exacta: `RSI_R_3_0_Core_Sprint1_F_escape_COMPLETO.zip`, SHA-256 `087e51aa042531805d74dc6c2e60e118cbc08d4ad37ca11d663d1037648c1d1f`. El manifiesto de 344 ficheros de la base pasó íntegramente antes de modificar la copia de trabajo (`logs/G2_preflight/integrity_before.log`). Se mantienen los protocolos `PROTOCOL_V2.md`, §4, y `PROTOCOL_V21.md`, §3, dentro del paquete. No se toca el ZIP base. Los 60 resultados previos y los 20 de F_escape, sus referencias, los informes y la evidencia histórica quedan inmutables. No se ejecutan poblaciones nuevas, ni se consultan las semillas piloto o confirmatorias. Los ensayos descritos son diagnósticos acotados, no evidencia confirmatoria ni réplica independiente.

La finalidad de Sprint 2 sigue siendo demostrar ahorro neto amortizado y ventaja causal de mecanismos adquiridos a igual U. La finalidad no se reduce a almacenar macros ni a mejorar un benchmark. Este paquete implementa y somete a pruebas las bases necesarias, pero no satisface todavía la definición completa de Sprint 2.

## 2. Hallazgos previos en los fuentes

`DualLibrary` exponía simultáneamente todas las primitivas objeto a la gramática, al observador, a los certificados y al programa de ejecución. Esto impide retener conocimiento sin pagar en cada tarea el aumento de ramificación. Separar únicamente `task_extra_grammar` no basta: los límites de tamaño y las leyes algebraicas deben concordar con la gramática visible, mientras que las definiciones necesarias para ejecutar un helper compuesto deben seguir disponibles.

`RSIConfig` prohíbe expresamente `escape_mode='heuristic_v1'` con `use_stitch=True`. No se elimina esta comprobación en el preflight: abrirla sin adaptar admisión, auditoría, memoria de rotación y coste de descubrimiento introduciría una configuración no validada. `allow_second_order=False` histórico tampoco constituye una congelación completa de las ranuras meta, puesto que la ruta de candidatos conjuntos es distinta. Se añade una congelación explícita para los ensayos aislados.

`policy_components_corpus` deduplicaba componentes completos. El indexador de Stitch ya recorría subárboles; el problema concreto es perder la multiplicidad de ocurrencias en diferentes ranuras cuando coinciden exactamente los componentes. No se reescribe innecesariamente Stitch.

## 3. Implementación: biblioteca contextual

Nuevo módulo `rsi_r_2/contextual_memory.py`:

- `ActiveLibrary(retained, visible_names)` es una vista inmutable de `DualLibrary`; no muta ni expulsa la biblioteca retenida. `retained_items` contiene las primitivas objeto conservadas. La capacidad de la vista es de cero a dos producciones distintas.
- `executable_dependency_closure` comprueba nombres únicos, inexistencia de colisiones con operadores base, orden topológico y resolución de dependencias. Devuelve las definiciones en orden de retención. Una dependencia puede estar en el programa ejecutable sin estar en la gramática de búsqueda ni en `operator_codes` ni en las leyes algebraicas visibles.
- El programa obtiene `task_extra_defs` del cierre; la gramática y los pesos, de las producciones seleccionadas. La política y sus operaciones meta se ligan a la biblioteca retenida. Se mantiene la semántica exacta de las macros certificadas. La certificación completa se realiza en la adquisición y en la auditoría; la vista supone una biblioteca previamente certificada, no certifica por sí sola el catálogo entero.
- `select_active_library` recibe exclusivamente `solver_view`. Rechaza una tarea con `expected`, máscaras inválidas o valores no nulos fuera de la máscara. Enumera proyecciones de los argumentos de cada macro sobre variables de la tarea, compara únicamente filas observadas y obtiene una relevancia observable (no un estimador garantizado de ahorro U).
- La decisión usa `Scheduler.score_abstraction_features`, es decir, la ranura `library` existente ejecutada en VM y cobrada al Ledger. Solo se eligen puntuaciones positivas; el orden de desempate es el índice de retención. La selección no consulta `solved`, held ni transfer.

### 3.1 Contrato provisional de rasgos de activación

Se utiliza el vector de 12 enteros existente y el clamp `library`, con las siguientes interpretaciones de activación, distintas de las de admisión original:

| Campo | Valor |
|---|---|
| cost | Nodos del cuerpo de la macro |
| bound | Aridad |
| nodes | Nodos del cuerpo |
| holes | Aridad |
| depth | Profundidad AST |
| remaining | Anchura de la tarea |
| refuted | 0 |
| undecided | Proporción observada no ajustada, ×1000 |
| matched | Mejor ajuste observado, ×1000 |
| residual | Proporción de filas no observadas, ×1000 |
| gain | Diferencia de ajuste respecto al mejor literal/constante, ×1000 |
| ready_holes | Proxy estructural no negativo de compresión, limitado a 1000 |

La enumeración cuenta `obs_ops` por cada consulta lógica de máscara/bit, y la ejecución del selector cobra `vm_steps`. No se usan CPU/RSS en las decisiones. Este mapa de rasgos es una decisión de ingeniería del preflight, no estaba fijado por los protocolos. En particular, el ajuste de una macro completa no demuestra utilidad como subárbol, y usar una misma ranura para admisión y activación con rasgos de significado distinto exige una decisión explícita antes de una campaña G2. No se presenta la elección provisional como regularizador óptimo.

### 3.2 Integración optativa en el evaluador

`tasks.evaluate(..., active_limit=None)` mantiene el comportamiento histórico por defecto. Un entero de 0 a 2 activa la selección por episodio; 0 deshabilita todas las macros objeto visibles. Por tarea, se reconstruyen los límites del modelo de tamaño para la vista. Los resultados incluyen `contextual_memory` con producciones visibles, cierre, puntuaciones, decisiones y coste de activación. La cabecera de biblioteca sigue informando las primitivas retenidas. El modo apagado omite la nueva telemetría y mantiene la trayectoria lógica observada en las reproducciones históricas.

`audit_contextual_evaluation` repite la selección desde política, biblioteca y filas observadas; verifica la igualdad de los registros y audita la semántica mediante la auditoría existente. Examina además todos los AST de búsqueda cuando hay traza y rechaza cualquier llamada directa a macro no visible. Comprueba la tarifa congelada de los contadores de activación; no constituye una reproducción independiente de todas las operaciones U ni está conectado todavía a `audit_generation`/`audit_campaign` para G2.

## 4. Contabilidad de amortización

Nuevo módulo `phase_law.py`. Trabaja con episodios pareados únicos, valores U enteros no negativos y `Fraction` para evitar aproximaciones de agregación. Si `D` no está disponible, `net_U=None`; no se asigna un coste de descubrimiento cero por comodidad. Para cada episodio, la evaluación activa incluye M de activación; se sustrae ese M antes de calcular el ahorro bruto del resolutor y se descuenta exactamente una vez al final. El M medido aquí comprende selección y preparación de límites, mientras que la construcción algebraica restante y ejecución se incluyen en el coste del resolutor. Se distingue otro mantenimiento si se dispone de su medición. No se ha implementado todavía el catálogo persistente de transacciones de adquisición D/M por generación ni su integración SQLite.

La identidad calculada es `N*(rho*Bc - (1-rho)*Ac) - D - M`. Los episodios sin ahorro cuentan en el grupo no beneficiado; los neutros aportan cero a su media. No confundir ahorro bruto con ahorro neto ni cobertura observacional con solución oculta.

## 5. Profundidad y multiplicidad de abstracciones meta

`stitch.policy_components_corpus`, `extract_policy_candidates` y `evolve_dual_library` aceptan el modo optativo de preservar ocurrencias. El modo histórico continúa deduplicando componentes. El nuevo modo contabiliza sitios reales por ranura/política; el archivo de entrada debe seguir deduplicado por el mecanismo histórico. No se generan duplicados sintéticos en la ruta productiva.

Se añade `object_mutation_roots(policy, depth)` para raíces dirigidas de profundidad 1 o 2, limitadas a las tres ranuras objeto y una coadaptación queue/prune; las meta permanecen invariables. `evolve_policy` recibe `freeze_meta=True` solo con raíces explícitas y `allow_second_order=False`, y rechaza cualquier modificación de la sintaxis de las ranuras meta en el filtro. `active_limit` se propaga a todas las evaluaciones internas de `evolve_policy` cuando se activa; el alias histórico llama al evaluador sin el parámetro nuevo. El cambio no abre todavía el modo de población de profundidad 2 sobre las seis ranuras.

Prueba dirigida (fixture, no mecanismo adquirido): una política con el mismo componente compuesto en seis ranuras produce 1 componente con deduplicación y 6 con preservación de ocurrencias. Stitch encuentra una abstracción certificada no redundante con 6 usos y ganancia MDL de 22 nodos. Coste lógico de descubrimiento: 30.153.610 U. Se guardan los seis candidatos en `logs/G2_preflight/meta_discovery_fixture.json`. No se demuestra aún que una población produzca y reutilice un `mabs_k` con ganancia externa.

## 6. Microensayo real de productividad

Nuevo módulo `productivity_assay.py`. `SubLedger` tiene techo independiente, reserva local y contadores propios, pero cada evento aceptado se carga también al padre único. Una denegación local no marca al padre como agotado; una denegación real del padre se propaga. No se crea una cuenta de cómputo gratuita. La prueba fuerza ambas clases de agotamiento y comprueba identidad exacta.

`compose_mechanism` conserva las tres ranuras objeto de la instantánea y sustituye las meta por las del mecanismo. Las macros se expanden antes de volver a ligar para evitar colisiones de nombres entre bibliotecas. El tratamiento definitivo de dependencias meta transplantadas, compresión y el límite de tamaño AST sigue pendiente. `run_productivity_assay` ejecuta dos aprendizajes reales mediante el `evolve_policy` existente con mismo S, bancos, límites de expansión y topes U; el banco puente se usa posteriormente, no se entrega al aprendiz. Los registros de evaluación se proyectan a observaciones. Se verifican IDs no solapados; falta validar también disjunción de tablas y semillas en un futuro protocolo general. En los ensayos descritos se usan bancos canónicos de anchuras 3 y 4 y particiones de dev. La serialización de publicación se excluye explícitamente del Ledger, como en el runner; una corrección durante la prueba evitó mezclar ese coste con U de aprendizaje.

Este componente todavía no reemplaza `evaluate_second_order_gain` en producción: no se incorporan los resultados a la admisión ni al ranking, ni se descubre nueva biblioteca dentro del microensayo. Los mecanismos se congelan, las ranuras objeto evolucionan y la biblioteca retenida se mantiene fija. Por ello la evaluación de mecanismos `library` cuando la biblioteca está vacía no puede demostrar productividad de adquisición. La ruta interior usa Pareto, lote, raíces dirigidas, escape off y no utiliza el puente externo para seleccionar. Es una implementación real del ensayo de aprendizaje objeto, pero aún no la evaluación completa del mecanismo de aprendizaje de G2. Se debe implementar la adquisición contextual dentro del ensayo, un banco de validación interior disjunto y, si se quiere conservar F_escape en el interior, un puente interior separado del puente de evaluación.

### 6.1 Ensayo real pequeño

Semilla 60332, cuatro tareas de desarrollo separadas 2+2, dos tareas puente. Topes 600.000.000 U por aprendizaje y 150.000.000 U por evaluación; profundidad 2, `meta_limit=24`, `meta_budget=20`, `max_evals=2`, presupuestos objeto 80/120 expansiones. Referencia ancestral, candidato con cambio en `meta_queue` a `bound` (coincide con la ranura presente en el estado F_escape histórico). Biblioteca vacía. Ambos aprendizajes promueven un candidato objeto y evalúan un candidato; se conservan exactamente las ranuras meta.

| Mecanismo | Aprendizaje U | Puente U | Consistentes puente |
|---|---:|---:|---:|
| Referencia | 284.770.500 | 104.676.930 | 0/2 |
| Candidato | 284.783.182 | 104.676.930 | 0/2 |

U padre total: 778.907.542. Resultado no informativo para productividad: cobertura nula y coste puente idéntico. No autoriza ninguna promoción. Datos en `logs/G2_preflight/real_assay.json`.

## 7. Ensayo de adquisición real desde el corpus histórico

Se tomó sin modificar el estado G20 de F_escape/60332: política resolutora y 24 AST de corpus derivados de desarrollo. Para el diagnóstico se impuso externamente `library=gain`, manteniendo las otras cinco ranuras del estado. Esta es una intervención humana, no un mecanismo adquirido en G2. Se ejecutó descubrimiento Stitch real, sin los fixtures de candidatos de meta-evaluación; selección MDL a través de la VM, certificación y recertificación. Se admitieron 2 de los 6 candidatos finales: `abs_0(h0,h1,h2)=op_diff(h0,op_diff(h1,h2))` y `abs_1(h0)=op_xor(1,h0)`. D total medido 28.275.915 U y 22 comprobaciones de certificación registradas. El coste incluye extracción, admisión, incorporación y certificación, no es una atribución arbitraria por macro.

Se evaluaron las seis tareas canónicas de `val_bridge` de 60332 con el mismo resolutor y presupuesto de 900 expansiones por tarea, refinamiento 80. Tres brazos: biblioteca vacía; mismas dos macros siempre visibles; catálogo retenido con activación contextual hasta dos. No se usó `transfer` ni se escogió la configuración a partir de las salidas. Todas las filas son observaciones, no métricas de solución oculta.

| Brazo | Consistentes | DAG | Nodos comprimidos | Expansiones | U |
|---|---:|---:|---:|---:|---:|
| Sin memoria | 6/6 | 21 | 48 | 1.177 | 485.838.678 |
| Global | 6/6 | 21 | 44 | 1.160 | 619.306.256 |
| Contextual | 6/6 | 21 | 48 | 1.212 | 569.427.788 |

| ID | Sin memoria U | Global U | Contextual U | Activas |
|---|---:|---:|---:|---|
| 15897ffe9db7d584 | 49.974.016 | 37.482.520 | 51.562.656 | ninguna |
| 40692a06630886f2 | 40.898.539 | 74.622.892 | 42.487.179 | ninguna |
| dc2b7c31536ca005 | 188.140.929 | 197.757.810 | 243.061.038 | abs_0 |
| 2a9bfe2c7061b35f | 124.697.562 | 160.363.466 | 126.286.202 | ninguna |
| 92c7c5b80dc6090b | 39.535.013 | 71.861.504 | 50.431.259 | abs_0 |
| e1a492a6f3d33fa8 | 42.592.619 | 77.218.064 | 55.599.454 | abs_0 |

La activación elige abs_0 en tres tareas, ninguna en las otras tres, nunca abs_1. En este ensayo la relevancia observacional propuesta no predice ahorro frente a no memoria. El brazo contextual gasta 8,05% menos que global y 17,21% más que sin memoria. Su coste de activación es 9.497.151 U. Ahorro bruto de ejecución frente a global 59.375.619 U; después de M, 49.878.468 U (D cancela porque es el mismo catálogo). Frente a no memoria, ahorro bruto -74.091.959 U; neto antes de D -83.589.110 U; incluyendo D, -111.865.025 U. Tampoco preserva la ventaja de compresión del global (44 vs 48 nodos). Este resultado es negativo respecto al objetivo Gate 2 y no justifica afirmar amortización positiva. Un banco de seis tareas de una sola semilla, ya usado en desarrollo histórico, no da inferencia poblacional ni fuera de distribución; se conserva como diagnóstico de mecanismo. Evidencia: `logs/G2_preflight/discovery_and_activation.json` y `.log`.

## 8. Trasplantes: prueba mecánica de cuatro brazos

`diagnostics/transplant_preflight.py` usa el estado F_escape G20 de 60332 como E, no un mecanismo adquirido en G2. Se cruzan las ranuras objeto de A/E y las meta de A/E. Se usa una partición 3+3 de dev, seis tareas de puente, topes iguales de 850.000.000 U de aprendizaje y 750.000.000 U de evaluación por brazo, máximo tres evaluaciones candidatas, profundidad 2, 40 expansiones meta, 24 candidatos. Techo padre 6.500.000.000 U. Biblioteca vacía. Los cuatro aprendizajes terminan; no se presupone que una cuota igual implique consumo igual.

| Brazo | Aprendizaje U | Puente U antes de truncar | Promoción objeto | Resultado puente |
|---|---:|---:|---|---|
| AA | 765.010.407 | 749.999.660 | Sí | Incompleto |
| AE | 765.009.425 | 749.999.660 | Sí | Incompleto |
| EA | 567.761.540 | 749.999.128 | No | Incompleto |
| EE | 567.701.624 | 749.999.128 | No | Incompleto |

U padre total 5.665.480.572. No se puede comparar AE con AA ni EE con EA a partir de estos resultados: ninguno dispone de evaluación puente completa. El truncamiento no se interpreta como cero soluciones ni como empate, y no se aumenta a posteriori la cuota. Estos resultados son una prueba real de necesidad de dimensionar un microensayo válido. La evaluación exterior de diagnóstico y el aprendizaje interior deben dimensionarse separadamente, sin relajar la cuota de generación cuando el ensayo forme parte de una decisión cognitiva. Datos: `logs/G2_preflight/transplant.json`.

## 9. Pruebas y compatibilidad

| Verificación ejecutada en esta entrega | Resultado |
|---|---|
| `test_G2_memory.py` | 7/7 |
| `test_G2_assay.py` | 4/4 |
| `test_F0.py` | 8/8 |
| `test_F1_fast.py` | 11/11 |
| `test_checkpoints.py` | 5/5, repetición íntegra posterior a una llamada interrumpida |
| Test histórico de arquitectura exacta | 1/1 |
| Reproducción F_bridge/60332/G0 | Identidad exacta |
| Reproducción F_escape/60332/G0 | Identidad exacta |
| Suite histórica completa de 122 y 10 de F_escape | No reejecutadas íntegramente en esta entrega |

El total de casos de unittest ejecutados con resultado final favorable es 36, no 156. Las dos reproducciones de prefijos se cuentan aparte. Los logs históricos se conservan como evidencia de Sprint 1 y no acreditan esta versión. Los nuevos logs están en `logs/G2_preflight/`. El primer intento de ejecutar checkpoints en una llamada combinada se interrumpió; el archivo `test_checkpoints.log` documenta el prefijo, `test_checkpoints_replay.log` documenta los cinco casos de la repetición exitosa.

| Brazo, semilla y generación | U | SHA lógico/semantic_digest |
|---|---:|---|
| F_bridge 60332 G0 | 6.257.793.564 | `3d5ed07acf13a15e9f29939fc93cf664f95b846723d312f6943704827789a970` |
| F_escape 60332 G0 | 6.257.793.605 | `e5800bcb925781ace2824c2717e7dc2914e4e4cbd879bf457694025386686c0c` |

Se ejecutaron realmente las transiciones usando los checkpoints temporales y se compararon los hashes, los estados y todos los contadores lógicos de los prefijos históricos. Es evidencia limitada a esas dos transiciones; no se extrapola a toda trayectoria ni a todas las variantes.

DAG: de 24 módulos y 93 aristas a 27 módulos y 103 aristas; cero aristas antiguas eliminadas, grafo acíclico, sin dependencias externas. Las diez nuevas aristas se enumeran en `logs/G2_preflight/dag.json`: `tasks -> contextual_memory`; `contextual_memory -> algebra, core, policy, resource_meter, stitch`; `productivity_assay -> core, policy, resource_meter, tasks`. `phase_law` no depende de módulos internos. Se actualizaron exclusivamente las declaraciones de las expectativas arquitectónicas de nueve ficheros de tests, incluido el número exacto de módulos en la suite de cierre; no se eliminaron comprobaciones. Se pasó el test histórico de cierre exacto del DAG. Deben reejecutarse las restantes pruebas de arquitectura con toda la regresión al integrar G2.

## 10. Integridad y modificaciones

Del manifiesto histórico de 344 ficheros, 332 permanecen idénticos y 12 han cambiado: tres fuentes productivos (`tasks.py`, `meta_search.py`, `stitch.py`) y nueve ficheros de tests con expectativas de DAG. No se modificaron `rsi.py`, `campaign.py`, `resource_meter.py`, el runner poblacional, el gestor de checkpoints ni los datos históricos. Se añadieron tres módulos y scripts/evidencias de preflight. El manifiesto `SHA256SUMS_G2_PREFLIGHT.txt` cubre el paquete actual; no se espera que los hashes de los doce archivos modificados coincidan con el manifiesto antiguo. `DIFF_F_ESCAPE_TO_G2_PREFLIGHT.patch` documenta las diferencias en los Python y en las expectativas de tests. No se entregan bytecodes temporales.

## 11. Decisiones y bloqueos pendientes antes de la corrida G2

1. Fijar precompromiso del contrato de activación y admisión: rasgos observables que permitan aprender la productividad de una macro como subárbol y no solo como solución directa, mantenimiento D/M y sin comparar adaptativamente con held/transfer. El resultado negativo de §7 no prueba que la memoria contextual sea inviable; sí impide presentar el proxy actual como solución validada.
2. Incorporar el catálogo persistente de adquisiciones certificadas con evidencia y costes (objeto y meta), mantenerlo en estado y SQLite; auditar el cierre ejecutable y los episodios. Las nuevas vistas son reconstruibles, pero la persistencia del historial D/M no está cableada.
3. Integrar G2 con F_escape y Stitch de forma explícita, con guardia contextual y no con admisión global aplicada a todas las tareas. Determinar cómo se reinicia la memoria de escape al cambiar la biblioteca o representación; preservar la identidad del modo histórico.
4. Cablear profundidad 2 en población y pruebas de productividad de mabs_k. No basta el fixture de multiplicidad. La congelación meta del brazo control debe impedir mutaciones conjuntas, no solo las meta-only.
5. Completar el microensayo real: ejecutar adquisición de biblioteca y mecanismo de aprendizaje completo, no solo mutación objeto sobre catálogo fijo. Precomprometer cuota U de ensayo y criterio de admisión/ranking, manejar agotamiento padre frente a local, incluir evidencias verificables y sustituir las fixtures en la promoción solo para G2. El primer trasplante truncado justifica fijar subpresupuestos con base en costes de referencia sin usar el resultado para falsear la comparación. Auditar que las dos ramas tienen idénticos presupuestos máximos y bancos y que el puente externo no llega al aprendizaje.
6. Implementar los brazos `G2_contextual` y `G2_frozen_meta`, la auditoría independiente de cada nuevo estado, el control causal AA/EA/AE/EE con mecanismos realmente adquiridos y un lanzador condicionado a regresión integral. Los dos nombres no se han añadido a CONFIGS, precisamente para evitar un lanzamiento que interpretase el prototipo como completo.
7. Solo tras cerrar ingeniería y ejecutar de nuevo 122+8+11+5+10 y las pruebas G2, abrir las 20 semillas de cada brazo con techos congelados y checkpoints. Evaluar ahorro neto amortizado en transferencia frente a admisión global histórica y A, no únicamente ahorro de coste activo ni banco puente. Exigir al menos una ventaja causal de mecanismo adquirido a igual U en trasplante según Gate 2.

## 12. Dictamen

**Preflight de Sprint 2 ejecutado; integración productiva y Gate 2 pendientes.** La separación efectiva entre retención, visibilidad y ejecución es una mejora arquitectónica verificable. Los dos modos históricos reproducidos permanecen idénticos. No obstante, la primera adquisición real con selector provisional no amortiza su coste y el trasplante inicial se trunca. No se ha demostrado productividad metacognitiva superior, no se han ejecutado G2_contextual/G2_frozen_meta y no se ha abierto la cadena M0→M3. Este estado es deliberadamente explícito para no confundir ingeniería parcial con cumplimiento del objetivo original.
