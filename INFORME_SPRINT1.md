# RSI-R-3.0-Core — Sprint 1 (R-2.2-F)

**Estado:** implementación experimental y pruebas de aceptación. Consultar el cierre de ejecución al final. No es una demostración de Gate 1 ni de RSI recursiva. Semillas permitidas: 60332–60351 exclusivamente.

## 1. Protocolo y alcance

Se aplica la enmienda v2.1: U es tarifa abstracta de trabajo, no predicción del reloj físico. Se conserva `F0-events-v3` con los pesos exactos `(576, 373, 635)` para `vm_steps`, `obs_ops`, `qf_lia_ops`. La calibración original permanece congelada. El coste de CPU, RSS, expansión objeto y meta se informa aparte; los contadores no pretenden cubrir cada instrucción Python. La discrepancia previa de 19 operaciones observacionales no se borra ni se interpreta como invariancia universal. No se utilizan semillas piloto ni confirmatorias. Los datos históricos `F.0-AH` no se sobrescriben.

Techos duros: 6.500.000.000 U por generación y 72.000.000.000 U por campaña. Matriz: `A_capped`, `H_capped`, `F_bridge`, `F_bridge_stitch`, cada una con veinte semillas × veinte generaciones. `F_dom` se difiere según v2.1. Las compuertas se evalúan conjuntamente en F_bridge, por lo que este diseño no identifica por separado el efecto de Pareto y del puente. Comparar F_bridge_stitch con F_bridge identifica el paquete de habilitación de Stitch estricto, no el efecto aislado de la nueva guardia frente al Stitch histórico.

## 2. Modificaciones en los fuentes

### resource_meter.py — reserva transaccional

`Ledger` añade `work_limit`, `reserve_commit` y `release_commit`. `charge` comprueba la cota activa antes de contabilizar el evento; un evento impagable no se cobra ni ejecuta. Se conserva el límite duro original. En la selección por lotes, se reserva `min(250_000_000, effective_generation_limit // 10)` del saldo para cerrar una promoción ya evaluada. Es una decisión de ingeniería adicional, no una cifra del protocolo; se fijó antes de las nuevas campañas F, considerando los márgenes de los controles históricos. No se suma esta reserva al techo ni se asigna a una segunda cuenta de libre acceso. El límite de trabajo y la operación denegada quedan registrados. No se aplica esa reserva al modo de primera aceptación ancestral.

La reserva es finita, no una demostración matemática de suficiencia para todos los estados futuros. Si ni siquiera permite materializar el estado ganador, el runner conserva el estado anterior y marca `commit_failure`, que bloquea Gate 1. No se ejecutan certificaciones, reevaluaciones o decisiones cognitivas con un saldo ilimitado para salvar una promoción. La semántica de agotamiento no es idéntica a usar hasta el último U: se puede truncar anticipadamente para financiar el cierre. La diferencia se declara en el manifiesto.

### meta_search.py — evaluación por lotes con truncamiento y puente

Se añade `transactional`, `gate_mode`, `bridge_bank` y `bridge_budget` a `evolve_policy`. En lote transaccional se conservan las trazas de los candidatos que se evalúan en desarrollo. Si una evaluación se interrumpe por el saldo, solo entran en la selección los registros de evaluación completos, sin incorporar el candidato parcial. Se invoca el `select_winner` existente sobre el prefijo completado. Al llegar al ganador, se conservan las trazas ya registradas si se ha denegado la reevaluación; en el camino no truncado se mantiene la reevaluación original. Las trazas de candidatos no seleccionados no se vuelcan al registro observacional de comparación, preservando la estructura histórica. Se registra `completed_indices`, `budget_exhausted` y las disposiciones de candidatos no alcanzados. Si no hay ganador, motivo `no_improving_candidate:u_budget`. La validación incluye la construcción de su registro; un registro parcialmente construido no se considera transacción completada.

Para un candidato objeto que supera desarrollo y validación, se ejecuta `val_bridge` antes de la aceptación final y, cuando procede, antes del ensayo conjunto de segundo orden. El incumbente se evalúa como máximo una vez para el puente por metabúsqueda. Todos los ensayos del puente consumen el saldo padre; no son evaluaciones externas gratuitas. Se registra la comparación observacional completa y su veredicto. Los ensayos de segundo orden existentes permanecen intactos: no se afirma todavía productividad meta real (esa intervención pertenece a G).

### tasks.py — compuertas F.1 y F.2

`paired_obs_comparison(..., gate_mode='legacy'|'pareto_u')` conserva cobertura y veto Occam existentes. En `pareto_u`, el ahorro de DAG/AST no permite aceptar un candidato con incremento de expansiones o de U del banco; motivo `compression_cost_regression`. Una mejora de esfuerzo con sobrecoste U también se rechaza (`effort_cost_regression`). Una mejora de cobertura conserva la jerarquía histórica, conforme al protocolo. No se bloquea por nombre de operador. `bank_u` requiere medición entera no negativa; no sustituye U por expansiones. `bridge_comparison` exige cobertura observacional no inferior, y a igualdad de cobertura, U y expansiones no superiores. En modo biblioteca admite hasta +5% de U con cobertura no inferior. No utiliza `solved` ni etiquetas de filas ocultas.

### task_families.py — aprovisionamiento de val_bridge

`make_val_bridge` utiliza la sal `val_bridge_v1:{seed}`, anchura w+1 y seis tareas en la configuración poblacional. El banco fijo excluye las tablas de verdad del transfer histórico de diagnóstico. Se comprueba su disjunción por IDs y tablas frente a los bancos generados. La provisión se realiza fuera del saldo de aprendizaje, tal como en el protocolo, pero la evaluación del puente se carga completamente al saldo. La implementación actual exige bancos canónicos generados, no admite sobrescrituras arbitrarias de bancos en este modo: evita prometer disjunción no comprobada. La prueba cubre 20 semillas × 20 generaciones.

### rsi.py — configuración F y guardia estricta F.3

Se añaden `gate_mode`, `use_val_bridge`, `stitch_guard_mode`, `transactional`. Solo se serializan cuando difieren de los valores históricos, evitando cambiar registros legacy por una bandera redundante. `strict_u` requiere puente. `check_library_val_guard` conserva el camino `legacy`; en `strict_u` requiere ganancia de cobertura o compresión de nodos, ausencia de regresión Occam y U de validación <=110% del de referencia. Se comprueba además el puente <=105% y sin pérdida de consistencia. Al fallar, se revierte la admisión de primitivas de tarea. Se guardan el registro de la biblioteca de prueba y la observación candidata para auditoría, también en caso de rechazo. La adquisición de metaprimitivas sigue bajo el mecanismo anterior, no se atribuye a F una guardia de productividad meta todavía inexistente.

Para Stitch presupuestado se prepara un punto de control de política sin la nueva admisión de biblioteca. Su coste se carga al aprendiz. Si se agota el saldo en el paso de biblioteca, se conserva ese estado certificado y se registra `u_budget:library_rollback`. Si ya hubo denegación durante la metabúsqueda no se inicia una nueva exploración de biblioteca. La reserva de cierre puede fallar en casos no ensayados; el runner lo detecta de forma explícita.

### campaign.py — auditoría

Se amplían los invariantes de configuración, la verificación de IDs del puente, los ensayos de aceptación y la comprobación de la biblioteca candidata. La auditoría acepta únicamente un prefijo de evaluaciones si hay truncamiento registrado, reconstruye la selección y comprueba la consistencia de las compuertas. Se preserva el camino histórico. Nueve expectativas de dependencias de pruebas antiguas se adaptan a la nueva dependencia de meta_search respecto a resource_meter; no se suprimen las comprobaciones de aislamiento, aciclicidad o corrección.

### run_capped_population.py — ejecución independiente con estados nulos

Se usa un esquema nuevo `RSI-R-2.2-F-capped-v1`, para no simular observaciones dev/val cuando el saldo termina antes de completar una transición. Cada generación contiene estado previo/final con hash, genealogía, coste lógico, saldo acumulado, razón de truncamiento y evaluaciones diagnósticas de held/transfer en un saldo externo. Una transición normal contiene el `GenerationResult` completo. Una transición nula conserva exactamente el estado, no incluye un resultado de aprendizaje inventado. Si el techo acumulado provoca denegación se cierra la campaña lógica; las generaciones restantes son nulas y cuestan cero U de aprendizaje. Puede quedar un remanente no gastable o reservado: no se imputa como consumo. Las evaluaciones diagnósticas posteriores sí tienen coste externo. La escritura de campañas completas es atómica; la reanudación opera por semilla completada, no por generación interrumpida.

El runner verifica las identidades de U y las dos cotas, la continuidad de estado y genealogía, las transiciones nulas y el digest. Se corrigió una discrepancia de canonicalización de las claves numéricas de las trazas al pasar de objetos Python a JSON: se normaliza JSON antes de ordenar claves para el hash. El auditor externo `diagnostics/audit_capped.py` comprueba desde JSON frío los registros de generaciones comprometidas y las transiciones nulas. Las comprobaciones aritméticas de U no equivalen a reejecutar todos los contadores desde cero; las reproducciones exactas se documentan aparte.

## 3. Evidencia mecánica y controles

Los ensayos dirigidos de `test_F1_fast.py` usan cargas pequeñas y cuotas artificiales; no cuentan como campañas poblacionales. Se prueban regresiones por compresión y coste, ausencia de U medido, límites estrictos de Stitch, disjunción de 400 estados, invariancia de etiquetas ocultas, reserva, veinte pasos nulos y determinismo, continuidad con denegaciones generacionales, auditoría de lote truncado y conservación de un ganador. El caso con techo 650.000.000 U, 2 tareas, meta_limit=12, max_evals=6 valida dos candidatos antes de truncar, uno admisible y seleccionado, coste total 592.504.320 U; auditoría de 3.361 comprobaciones. El caso 550.000.000 U sin ganador completa una transición de 502.364.531 U, con 7.074 comprobaciones de auditoría. El caso normal 650.000.000 U y meta_limit=6 gasta 570.409.401 U, con 3.483 comprobaciones. El ensayo de campaña con cuota acumulada 20 M U finaliza 20 transiciones nulas, 17.998.198 U consumidos en la primera, cero en las 19 restantes; auditoría fría: 440 comprobaciones semánticas y 62 identidades de coste. El ensayo integrado de dos generaciones con Stitch incluye una promoción conservada tras truncamiento; 7.146 comprobaciones semánticas y 33 identidades de coste, sin fallos de cierre. Consultar logs y JSON correspondientes.

### Reutilización de A/H

Verificados hashes de los 40 archivos de campaña, digest de los resúmenes y 2.400 identidades de U. El script calcula, generación a generación, el margen contra el menor de los techos generacional y acumulado, descontando la reserva de cierre cuando corresponde. A: 20/20 elegibles; margen mínimo 8.356.249 U. H: 18/20 elegibles; margen mínimo 25.822.879 U. Solo 60342 y 60349 requieren reejecución. Los 760 pasos históricos elegibles no se etiquetan como nuevos. Tres replays H no truncados (60332-G2, 60345-G10, 60349-G19) conservan exactamente todos los contadores y el registro semántico normalizado, salvo la nueva bandera transaccional y telemetría de coste; auditorías de 18.247, 17.642 y 12.535 comprobaciones (48.424 en total). El campo auxiliar `policy_parity` de esos tres JSON iniciales quedó falso por comparación directa tupla/lista; `record_parity`, que incluye la política, es verdadero, y el comparador auxiliar se corrigió para ensayos posteriores. No se repitieron innecesariamente esos tres replays.

| H, estado histórico | U antiguo | U hasta denegación | resultado |
|---|---:|---:|---|
| 60342 G19 | 19.538.516.933 | 6.249.998.349 | QF_LIA, antes de candidato elegible |
| 60349 G15 | 19.478.471.011 | 6.249.998.565 | QF_LIA, antes de candidato elegible |

Son replays congelados; una nueva trayectoria puede divergir antes de esos estados. No constituyen reejecuciones evolutivas de esas dos semillas.

### Replays de las admisiones históricas de Stitch

Se reconstruyen los estados G_E1 60338-G8 y 60340-G12 usando el ZIP de Fase 0, incluyendo política, biblioteca, corpus y archivo de políticas. Se ejecuta la etapa de biblioteca con la guardia estricta, no toda la evolución.

| Semilla | Primitiva histórica propuesta | Consistentes ref/cand | Δ nodos comprimidos | U referencia / candidato | Motivo F.3 |
|---|---|---:|---:|---:|---|
| 60338 G8 | abs_0 | 6/6 | -1 | 116.615.479 / 189.836.464 (+62,79%) | val_strict_cost_regression |
| 60340 G12 | abs_0 | 6/6 | 0 | 106.393.923 / 144.853.528 (+36,15%) | val_strict_no_gain |

Ambas propuestas se vuelven a generar y se revierten. El puente no es invocado en estos dos casos porque ya fallan val_near. La primera era beneficiosa en transfer histórico, por lo que este resultado subraya el riesgo de descartar conocimiento contextualmente útil al exigir una guardia global; es una motivación, no una demostración, de la memoria retenida/activa de Fase 2.

## 4. Regresión y matriz

La primera corrida histórica produjo 115/122 y siete fallos de expectativas de dependencia de meta_search. Se actualizó exclusivamente la arista `meta_search -> resource_meter` en los mapas de las pruebas, sin eliminar las comprobaciones arquitectónicas. El registro original y el de la corrida consolidada se conservan. Véase cierre de ejecución abajo.

## 5. Cierre de esta ejecución (población parcial)

**Estado: NO EVALUABLE / Gate 1 no superado.** Se completó la implementación y la regresión, pero no la matriz F entera. Se inició el plan de 42 campañas nuevas con cuatro trabajadores; se interrumpió deliberadamente la ejecución tras conservar seis campañas completas. El código de salida 143 del proceso poblacional corresponde a SIGTERM solicitado, no a fallo de una prueba o de la VM. Las campañas en curso no se contabilizan. No quedan trabajos ejecutándose al entregar este paquete. Las ejecuciones completas se conservan por semilla, con hashes y digest; el comando de reanudación del README las reutiliza sin repetirlas. 

### 5.1. Regresión definitiva y verificación

- Suite histórica: **122/122** en una sola corrida continua (429,972 s de reloj de la suite, exit 0; `logs/regression_final.log`).
- F.0: 8/8 (`logs/test_F0.log`). F.1–F.3: 11/11 (`logs/test_F1_final.log`).
- Manifiesto de fuentes de población `POPULATION_SOURCE_SHA256.txt`: comprobado sin discrepancias al detener la corrida.
- 344 hashes AH previos verificados. No se modifica la calibración ni el lote de reservas.

### 5.2. Cobertura de la matriz

| Brazo | Reutilizadas | Nuevas completas | Total | Pendientes |
|---|---:|---:|---:|---:|
| A_capped | 20 | 0 | 20/20 | 0 |
| H_capped | 18 | 2 | 20/20 | 0 |
| F_bridge | 0 | 4 | 4/20 | 16 |
| F_bridge_stitch | 0 | 0 | 0/20 | 20 |
| Total | 38 | 6 | 44/80 | 36 |

Son 760 transiciones históricas reutilizadas y 120 nuevas transiciones registradas (de 840 nuevas previstas). De las 120 nuevas, 24 son nulas explícitas por cuota, 96 contienen un registro completo de generación. No equivalen a 120 generaciones con aprendizaje completado. Los 16 linajes restantes de F_bridge y los 20 de F_bridge_stitch quedan pendientes, así como la auditoría poblacional final y el dictamen Gate 1.

### 5.3. Controles A/H: población completa

| G20, sumas de 20 semillas | A_capped | H_capped |
|---|---:|---:|
| held, resueltas de 120 | 8 | 7 |
| transfer, resueltas de 120 | 84 | 85 |
| held U | 2.624.882.947 | 2.203.890.015 |
| transfer U | 10.704.179.613 | 13.262.447.963 |
| aprendizaje U acumulado | 1.001.859.813.577 | 1.304.487.894.158 |
| semillas con caída pico a G20 | 4 | 2 |
| transiciones truncadas/nulas | 0 | 23 |

H conserva una ventaja de coste held del 16,0 %, pero resuelve una tarea menos. En transfer H añade una solución y tiene un sobrecoste U del 23,90 % frente a A, con una mediana pareada del +16,89 %. Aprender con H cuesta un 30,21 % más. El límite de Gate 1 (+5 %) no queda satisfecho por H. La reducción de sus picos no elimina la inversión de escala.

Las dos nuevas H:

| Semilla | aprendizaje U | Completas | Nulas antes de cierre | Nulas tras agotar campaña | transfer resueltas | transfer U |
|---|---:|---:|---:|---:|---:|---:|
| 60342 | 71.749.997.347 | 4 | 9 | 7 | 4/6 | 394.044.194 |
| 60349 | 71.749.980.489 | 13 | 2 | 5 | 4/6 | 767.263.315 |

El truncamiento de H cambia su trayectoria respecto a la corrida sin límite; por eso no se sustituyeron estas dos semillas con el registro histórico. El saldo no utilizado al cerrar es aproximadamente la reserva de finalización. No se consume artificialmente para alcanzar el techo exacto.

### 5.4. F_bridge: resultados provisionales, cuatro semillas

| Semilla | transfer A | transfer F | U transfer A | U transfer F | U aprendizaje F | nulls |
|---|---:|---:|---:|---:|---:|---:|
| 60332 | 4 | 4 | 315.043.740 | 256.986.840 | 71.922.318.297 | 1 |
| 60333 | 3 | 4 | 933.314.109 | 799.253.639 | 68.645.020.188 | 0 |
| 60334 | 2 | 2 | 296.988.643 | 296.988.643 | 69.683.506.524 | 0 |
| 60335 | 4 | 4 | 395.526.136 | 395.526.136 | 69.885.834.610 | 0 |
| Total | 13/24 | 14/24 | 1.940.872.628 | 1.748.755.258 | 280.136.679.619 | 1 |

Frente a las cuatro A correspondientes, transferencia gana una tarea y U operativo baja un 9,90 %. Held conserva dos soluciones de 24 y U baja de 609.571.308 a 507.558.871. El aprendizaje A sumaba 202.545.877.215 U y F suma 280.136.679.619 U (+38,31 %). No se registra una promoción por compresión con regresión de coste en las cuatro F. Ninguna pierde cobertura transfer entre el pico registrado y G20. Hay cinco transiciones truncadas (cuatro con registro completo y una nula). No hay fallos de cierre. No se puede extrapolar esta submuestra de cuatro semillas a 20 ni declarar no-inferioridad poblacional. El brazo F_bridge_stitch solo dispone de ensayos mecánicos y replays de la guardia, no de campañas 20×20 terminadas.

### 5.5. Auditoría fría de las seis campañas nuevas

| Brazo | Semilla | Comprobaciones semánticas | Identidades de coste | Fallos de cierre |
|---|---:|---:|---:|---:|
| H_capped | 60342 | 106.364 | 123 | 0 |
| H_capped | 60349 | 213.292 | 238 | 0 |
| F_bridge | 60332 | 255.193 | 338 | 0 |
| F_bridge | 60333 | 305.404 | 346 | 0 |
| F_bridge | 60334 | 283.746 | 350 | 0 |
| F_bridge | 60335 | 277.002 | 343 | 0 |
| Total | 6 | **1.441.001** | **1.738** | **0** |

Las auditorías verifican transiciones nulas, estados registrados y coste, no implican que todo intento abortado pueda reconstruirse como un `GenerationResult` inexistente. Los registros de denegación y la identidad de coste preservan la distinción. Las seis auditorías se han ejecutado desde los archivos gzip guardados.

### 5.6. Decisión y limitaciones

El umbral para F es al menos 83/120 transfer y U agregado no superior a 11.239.388.593 (A +5 %, redondeado hacia abajo). Las pruebas de ingeniería pasan, pero no se ha contrastado la puerta poblacional. La tarifa lógica se mantiene como convención determinista, no como prueba de equivalencia de CPU. La reserva de cierre es una aproximación finita, y la ejecución disponible no prueba suficiencia universal. El brazo F combina Pareto y puente; no identifica su contribución individual. La guardia estricta no demuestra aún amortización de biblioteca y puede rechazar una primitiva contextualmente útil. No se modifica el criterio después de ver esta submuestra. No se inicia Sprint 2 ni se consume ningún piloto ni semilla confirmatoria.

Para completar, usar el comando de reanudación de `README_SPRINT1.md` con el paquete AH anterior; comprobar las 36 campañas pendientes, los seis registros ya guardados y las 38 referencias. Ejecutar el análisis poblacional y auditorías prescritas, incluyendo el brazo Stitch. Solo entonces emitir un GO/NO-GO cuantitativo. Los CSV y JSON de `analysis_F` distinguen el origen histórico y nuevo y enumeran explícitamente las semillas ausentes.

### 5.7. Telemetría de las cuatro F y una objeción causal importante

En las 80 transiciones F hay 14 evaluaciones completas de candidatos que alcanzaron el puente: **14 pasaron, 0 fueron rechazados**. La telemetría suma 26.816.295.570 U en ensayos del puente (9,57 % del U de aprendizaje de esas cuatro campañas), contando la referencia cacheada una vez en cada metabúsqueda con comparaciones registradas. Puede quedar trabajo de un ensayo abortado en el saldo padre sin una comparación completa de puente. Hubo 11 promociones objeto, 4 meta-only y 0 conjuntas; las ranuras modificadas son queue, prune y meta_queue. Esto no demuestra que el puente explique la mejora provisional: no ha rechazado ningún candidato que completara esa etapa en la submuestra; el cambio de compuerta Pareto, la distribución temporal del presupuesto y los truncamientos son factores alternativos. El CSV `analysis_F/F_new_telemetry.csv` incluye los contadores por semilla. No se atribuye al puente un beneficio causal separado sin un control adicional.
