# RSI-R-3.0-Core — Fase 1 / F.0: instrumentación y calibración de U

**Estado:** hito intermedio del paso 1.1. No es el cierre de Fase 1 ni una validación de RSI-R-2.2-F.  
**Base:** Fase 0 congelada, protocolo v2.0 y acta de preejecución incluidos sin modificación.  
**Lote:** exclusivamente semillas diagnósticas 60332–60351 en calibración.  
**Objetivo:** construir una unidad lógica reproducible y jerárquica antes de cambiar las compuertas y validar el cambio de escala.

## 1. Decisiones y alcance

El coste histórico de A y H no se puede reconstruir a partir de CPU y expansiones: no estaban registrados todos los eventos necesarios. Se mantiene la fórmula U = alpha_vm * vm_steps + alpha_obs * obs_ops + alpha_lia * qf_lia_ops, con pesos enteros positivos. Los cinco contadores se conservan separadamente; no se suman expansiones y segundos. CPU y RSS son métricas externas. Los pesos se calibran fuera del aprendiz y la política no recibe el reloj como rasgo. La evaluación científica de held/transfer no puede gastar el presupuesto del aprendiz. La fase posterior usará `val_bridge` como control de escala principal y `F_dom` como regularizador ablatable, nunca como lista negra de expresiones. No se han alterado todavía las compuertas de promoción, la biblioteca, la gramática ni los objetivos.

Referencias históricas en G20, no equivalentes aún a mediciones U:

| Brazo | held resueltas | held expansiones | transfer resueltas | transfer expansiones |
|---|---:|---:|---:|---:|
| A_R21_no_stitch | 8/120 | 8326 | 84/120 | 26098 |
| H_E1_no_stitch | 7/120 | 7427 | 84/120 | 32694 |
| G_E1 | 8/120 | 7705 | 84/120 | 33042 |

H cuesta 25,27% más expansiones en transferencia que A; reduce 10,80% las expansiones held con una tarea menos resuelta. No interpretar ese ahorro como dominancia.

## 2. Modificaciones de código

El diff `DIFF_FASE0.patch` contiene todos los cambios frente al núcleo de Fase 0. `resource_meter.py` introduce un `Ledger` activo por contexto, sin dependencia del resolutor. La carga de un evento se valida antes de exceder el límite; `BudgetExhausted` indica que la transición no puede completarse. El fuel local de una invocación continúa limitando la VM, pero reiniciarlo no repone el saldo acumulativo del padre. Las llamadas anidadas utilizan el mismo contexto salvo ámbitos expresamente aislados. El gasto de una operación que falla por fuel local queda registrado; un evento denegado por el presupuesto padre no se ejecuta ni carga. La exclusión de una generación incompleta es transaccional a nivel de retorno: no se implementa todavía un checkpoint de generación parcial.

| Archivo | Cambio |
|---|---|
| `resource_meter.py` | ContextVar, ledger, pesos, límite, snapshots y diferencias, RSS de proceso, excepciones. |
| `vm.py` / `policy.py` | Registro de ticks y separación conceptual de fuel local/saldo padre. |
| `core.py`, `algebra.py`, `circuit.py` | Visitas estructurales, canonicalización, cotas y rasgos. |
| `reachability.py`, `meta_cegar.py`, `probe_bank.py` | Eventos de observación y probes. |
| `qf_lia.py` | Eventos de construcción/manipulación y examen de restricciones. |
| `search.py` | Eventos de trabajo de candidatos y expansión objeto/meta separadas. |
| `stitch.py` | Trabajo de patrones instrumentado y propagación del agotamiento del presupuesto. |
| `tasks.py` | Coste por banco; normalización de caché de gramática al medir. |
| `rsi.py` | Normalización de cachés de gramática y fixtures al inicio de generación, coste de provisión de bancos separado, registro de coste de aprendizaje, scopes separados para reservas. |
| `campaign.py` | Opciones de instrumentación por generación, presupuesto padre nuevo, medición separada de seed holdouts. |
| `run_metered_population.py` | Runner reanudable por campaña A/H, 20×20 por brazo, control de versión/pesos, paridad semántica y digest separado de costes. |

Los eventos `obs_ops` y `qf_lia_ops` son proxies lógicos definidos por visitas instrumentadas; **no** son instrucciones Python ni una demostración de contabilización exhaustiva de todas las operaciones internas. `obj_exp` y `meta_exp` no pesan directamente en U para respetar la fórmula del protocolo. El contador de RSS mide pico del proceso, no memoria incremental por generación. La provisión de bancos queda fuera del saldo lógico del aprendiz y se registra su CPU; auditorías externas y serialización tampoco equivalen a coste lógico de aprendizaje. Queda por completar una contabilidad explícita de toda la infraestructura y demostrar cobertura del contador para los futuros bancos puente y las guardias F.

## 3. Calibración: procedimiento y hallazgos

Se usa CPU de proceso en nanosegundos (AMD EPYC 9V74, Python 3.13.5 en el entorno de ejecución), no tiempo de pared. La calibración de v1–v3 usa mínimos cuadrados relativos sin intercepto, pesos positivos, cuantizados a enteros. La v4 mantiene la versión de eventos v3, pero incorpora restricciones de medias por familia. No son cuatro versiones del algoritmo RSI, sino cuatro intentos de validar la unidad de medida.

Las reglas cuantitativas adicionales decididas para este hito antes de los ensayos son: mediana del error relativo absoluto <=20%, P90 <=35%, máximo sesgo absoluto de las medias de ratios predicho/medido por familia <=25%. Las tres deben cumplirse en datos de validación. Estas reglas no formaban parte cuantitativa del protocolo v2.0 y no deben confundirse con los márgenes de no-inferioridad de Gate 1.

| Intento | Entrenamiento | Validación | Cargas | Peso VM / Obs / LIA | Mediana | P90 | Sesgo máximo | Resultado |
|---|---|---|---:|---|---:|---:|---:|---|
| v1 | 60332–35 | 60336–37 | 78 | 537 / 453 / 638 | 41,35% | 46,62% | 47,81% | No-Go |
| v2 | 60338–41 | 60342–43 | 78 | 488 / 430 / 676 | 24,03% | 40,99% | 41,95% | No-Go |
| v3 | 60344–47 | 60348–49 | 102 | 499 / 417 / 651 | 10,18% | 31,64% | 35,87% | No-Go |

v1 infravalora el coste de las generaciones completas (ratio medio 0,522). v2 amplía los recuentos estructurales y reduce esa infravaloración (ratio 0,737) pero no satisface los umbrales. Se detectaron dos fuentes de no determinismo/contaminación del coste: cachés precalentadas y construcción de reservas dentro del ámbito del aprendiz. v3 las corrige y añade 24 estados archivados A/H de G5/G15 además de las cargas iniciales, bancos de w3/w4 y microensayos de VM, observador y QF_LIA. El ratio de generaciones de validación es 0,964; el problema residual está principalmente en el observador (1,359). Por ello no se usa v3 como calibración aprobada.

Los datos de CPU de los microensayos repetidos no son nuevas tareas evolutivas independientes. Cada fila es una medición de carga; el error de validación es un diagnóstico de la unidad lógica, no una prueba estadística de RSI. Se incluyen estados compactos de replay y registros de ejecución, así como los intentos fallidos completos. Los lotes de validación se eligen antes de cada nueva medición; todos pertenecen a desarrollo/diagnóstico, nunca a confirmación. La elección iterativa de instrumentación a partir de las calibraciones previas no se debe confundir con una validación independiente sobre un lote confirmatorio.

## 4. Pruebas y compatibilidad

- Ocho pruebas nuevas dirigidas: 8/8. Incluyen presupuesto denegado antes de cargo, conservación padre tras reset local, varias instancias y fuel fallido, scopes, paridad QF_LIA, invariancia a etiquetas ocultas, transacción y aislamiento de reservas, arquitectura.
- Campaña corta de dos generaciones (2 tareas por banco): registro semántico completo idéntico tras eliminar métricas nuevas/temporales; digest recalculado coincide; 6230 comprobaciones de `audit_campaign` superadas. No se contabiliza como una campaña del protocolo 20×20.
- Regresión histórica: 116/122 en ejecución completa inicial; seis fallos exclusivamente de expectativas del DAG anterior. Se han corregido solo las listas de dependencias permitidas, el nodo hoja `resource_meter` y el número de nodos (24). Los seis tests afectados pasan al reejecutarse individualmente. Se preservan los logs originales y de revalidación; no se afirma una segunda ejecución integral de 122/122. El grafo conserva aciclicidad y las restricciones de aislamiento. La parte de calibración usa NumPy/SciPy fuera del núcleo; el núcleo no añade dependencia externa (usa `resource` de Python para RSS en Linux).
- El runner se ha comprobado por igualdad de configuración con A/H originales. Aún no se ha validado una población completa con el nuevo contador. El digest histórico se conserva separado del digest de contadores deterministas, y CPU/RSS no se incluyen en este último.

## 5. Criterio de continuidad

El protocolo exige calibrar U antes de comparar F. Las poblaciones de referencia y los brazos F se deben ejecutar a partir de la unidad válida, con bancos pareados y presupuesto de aprendizaje calibrado. El runner A/H exige un JSON con `passed=true` y versión compatible; con una calibración fallida bloquea la ejecución ponderada. La medición sin límite es útil para fijar el presupuesto, pero no es por sí misma una comparación a igualdad de presupuesto. El modo raw solo permite diagnósticos sin pesos.

No se ha cambiado el criterio de promoción ni añadido `val_bridge` o `F_dom` ni la guardia estricta de Stitch: esos son los pasos 1.2–1.4. No se han usado las semillas 65001–65005 o 70001–70020. La campaña 20×20 de cada brazo se mantiene como objetivo, no se sustituye por microensayos de calibración.

## 6. Resultado del cuarto intento: GO técnico de calibración

La v4 reutiliza las 102 mediciones v3 como entrenamiento; las 34 nuevas mediciones de 60350–60351 (incluidos ocho replays archivados G5/G15) se reservan para validar los pesos previamente sellados. La restricción de sesgo por familia en entrenamiento se fija en ±18% antes de redondear a enteros. El precompromiso SHA-256 se ha comprobado antes de medir. No se modifica la versión de eventos v3 ni los umbrales de aprobación; se conservan los pesos y las muestras de los intentos fallidos.

| Métrica fuera de muestra | v4 | Umbral | Cumplimiento |
|---|---:|---:|---|
| Mediana error relativo absoluto | 18,97% | <=20% | Sí |
| P90 error relativo absoluto | 23,14% | <=35% | Sí |
| Sesgo máximo por familia | 22,44% | <=25% | Sí |

**U congelada para las cargas diagnósticas medidas:** `U = 576*vm_steps + 373*obs_ops + 635*qf_lia_ops`. Unidad: nanosegundos equivalentes por evento, no segundos reales. El ajuste y el test nuevos constan en `results/calibration_v4/calibration.json`; el sello `U_FROZEN_MANIFEST.json` fija pesos, protocolo, fuentes y resultados. Las 292 mediciones acumuladas de los cuatro intentos incluyen 32 replays de estados históricos. Los pesos no se han modificado tras la última validación.

| Familia | Ratio medio predicción / CPU medida (validación v4) |
|---|---:|
| VM | 1,2244 |
| Observador | 1,2164 |
| QF_LIA | 0,9994 |
| Banco | 0,8148 |
| Generación | 0,8275 |

La mediana global empeora respecto a v3, pero mejora el peor sesgo y el P90. La generación continúa infravalorada en promedio un 17,25%; no es una equivalencia exacta a CPU ni una prueba de calibración universal. La validación contiene dos semillas y varias cargas repetidas, por lo que su independencia estadística es limitada. Un margen del 5% en U es un margen en el contador lógico, no una garantía de diferencia de CPU inferior al 5%. Informar ambos. Validar fuera de ajuste la cobertura de eventos para F y el banco puente; si se detecta cambio de distribución que invalide esta unidad, versionar y repetir las mediciones de los controles, en vez de reajustar pesos según los resultados de F.

## 7. Estado de ejecución y Gate 1

| Elemento | Estado |
|---|---|
| Instrumentación padre y tests específicos | Implementada, 8/8 |
| Calibración diagnóstica U | Aprobada según los tres umbrales técnicos; pesos congelados |
| Paridad de campaña corta | Aprobada (2 generaciones, bank_size=2) |
| Regresión histórica | 116/122 inicial; 6/6 revalidaciones específicas después de corregir las expectativas de arquitectura; repetición integral pendiente |
| A instrumentada 20×20 | 0/20 campañas nuevas |
| H instrumentada 20×20 | 0/20 campañas nuevas |
| F_bridge / F_dom / F_both | No implementadas ni ejecutadas (0/60 campañas) |
| Gate 1 | No evaluable; no superado todavía |
| Semillas confirmatorias | Intactas |

Se cierra esta entrega intermedia con la unidad candidata aprobada y los artefactos de reproducción. La aceptación de la calibración no equivale a superar Gate 1. No se ha estimado la no-inferioridad de F ni corregido todavía la inversión de escala. No quedan procesos de este hito ejecutándose. Próximo orden conforme al preflight: revalidación A/H 20×20, contabilidad de presupuesto igualado, compuerta Pareto, bridge, regularización ablatable, guardia Stitch y campañas F, con regresión y auditoría completas.

La integridad de la Fase 0 original se ha vuelto a verificar al cerrar el hito: 313/313 entradas SHA-256, sin discrepancias (`logs/phase0_integrity.log`).
