# RSI-R-3.0-Core — Sprint 2: microcierre A.3

**Fecha:** 1 de diciembre de 2026. **Estado:** diagnóstico ejecutado; fase A parcialmente resuelta, Fase B no autorizada bajo el protocolo vigente, Gate 2 no evaluable.

## 1. Alcance y punto de partida

Base: `RSI_R_3_0_Core_Sprint2_G2_A_microcierre_COMPLETO.zip`, SHA-256 `2562fd9b4956d43619cb3855cd54a22d0f60791c99b7c23c8c13baffc151ac75`. Los 80 resultados históricos permanecen congelados; los 38 controles históricos referenciados se auditan plenamente con el ZIP AH adicional. No se ejecutó ninguna campaña poblacional, semilla piloto ni confirmatoria. Se conservan 576, 373, 635 como pesos de `F0-events-v3`, 6.500.000.000 U por generación, 72.000.000.000 U por campaña y los contratos de Sprint 1. Los cambios se limitan a un perfil diagnóstico optativo, no al ejecutor poblacional.

Se persiguen dos objetivos diferentes: (a) evitar el coste recurrente de activar macros no productivas, sin ajustar umbrales de gain; (b) obtener microensayos comparativos reales y económicos. El éxito de estos objetivos no equivale por sí mismo a amortización, productividad de segundo orden ni superación de Gate 2. El protocolo de cierre original se conserva en `PROTOCOL_G2_CLOSURE.md`.

## 2. Decisiones fijadas antes de cada ensayo

`logs/G2_A3/precommit.json` congela la prueba de memoria, las cuotas internas y los bancos. No se cambia la puntuación `gain` ni la aridad máxima 2 de A.1. La evidencia de activación procede de `banks(seed,19,6,3)[validation]` con presupuesto de 500 expansiones y refinamiento 80; el diagnóstico externo usa las seis tareas `make_val_bridge(seed,6,3)` con 900 expansiones y refinamiento 80. Se usa el mismo corpus de `F_escape/G20`, la misma política diagnóstica con ranura `library=gain` definida externamente y el mismo procedimiento de extracción de A.2. La validación precede a la evaluación puente; no se actualiza evidencia desde el puente. Las tareas de val y puente son de distinta anchura e IDs disjuntos; val no es un banco confirmatorio independiente de la trayectoria histórica, por lo que estos resultados no son confirmatorios.

Para el microensayo reducido se usan los dos primeros elementos de cada uno de los tres bancos A.2, sin sustituir tareas por su resultado: 2+2 tareas w=3 y 2 puente w=4, 150/350 expansiones, refinamiento 40, profundidad 2, `meta_budget=20`, `meta_limit=24`, `max_evals=2`. Se precomprometen 300 M U de aprendizaje, 90 M U de adquisición y 205 M U de puente **por rama**, y techo conjunto de 1.200 M U. Se deja margen de 10 M U para contabilidad/comparación. No se modifica la cuota externa de trasplante de 2.500 M U ni la evaluación G20.

Tras el fracaso del ensayo ancestral se registra un segundo diagnóstico de viabilidad (`snapshot_probe_precommit.json`) antes de ejecutarlo: mismos bancos y cuotas, pero instantánea de resolutor `F_escape/60332/G20` y mecanismo de referencia histórico; el mecanismo candidato modifica solo `library=gain`, externamente. Es una elección diagnóstica posterior al primer fallo, no una confirmación ni una sustitución de la prueba ancestral.

## 3. Ingeniería A.3

| Fuente | Cambio |
|---|---|
| `contextual_memory.py` | `evidence_allows` comprueba identidad de definición (nombre, parámetros, cuerpo, aridad y código), identidad de política ligada, admisión y balance positivo de episodios. `select_active_library` recibe `evidence` o `probe_names` mutuamente excluyentes; catálogo sin evidencia positiva se abstiene antes de enumerar proyecciones. `None` conserva A.1. |
| `tasks.py` | `evaluate` recibe `activation_evidence` o `activation_probe_names`; registra solo los campos utilizados y permite auditoría de la selección. Los parámetros no se serializan en el camino histórico. |
| `productivity_assay.py` | `validate_contextual_macro` evalúa contrafactuales sobre val; `contextual_acquisition_step(evidence_mode=True)` bloquea propuestas sin evidencia. `run_productivity_assay` admite reserva de adquisición independiente y cuotas iguales, conserva las salidas antiguas si no se activa la opción, y añade `assay_complete` e `informative` como banderas diagnósticas. |

Para cada propuesta de aridad admisible se ejecutan pares por episodio, con misma política, tarea, presupuesto y biblioteca retenida. La referencia no puede activar macros (`activation_evidence={}`); el candidato puede probar una macro específica mediante la ruta diagnóstica `activation_probe_names`. La activación en la prueba conserva el selector por observaciones y la ranura `library`. Se guarda el ahorro U por episodio incluyendo el coste de activación, cobertura, expansiones y comparación Occam. Se exige balance total estrictamente positivo, al menos una activación, consistencia no nula en el banco, ausencia de regresiones de cobertura/parsimonia y no aumento de expansiones agregadas. Una pareja con consistencia cero en ambas ramas no es por sí sola regresión; el banco completo no puede quedar a cero. La tasa de episodios activos con ahorro positivo y su ahorro medio se guardan mediante enteros numerador/denominador. La activación posterior exige admisión y balance positivo, sin umbral sintonizado.

La guardia es una prueba empírica, no un certificado de productividad universal. No se interpreta el caso de macro rechazada como no descubrimiento: sus costes de extracción, certificación y prueba siguen imputados. La prueba de memoria conserva el catálogo propuesto íntegro, incluso definiciones no admitidas, solo para diagnóstico; el campo de evidencia impide que sean visibles. En el flujo real optativo `contextual_acquisition_step`, si ninguna propuesta supera la guardia, retorna la biblioteca de entrada. La integración persistente de catálogo D/M y la auditoría causal completa de sus registros son Fase B, no se han realizado aquí. La evidencia está ligada al cuerpo y política; aún debe ligarse al digest completo del cierre de dependencias para uso productivo. No hay aprendizaje de las reglas de activación a partir del puente.

## 4. Resultados de memoria contextual

### 4.1. Comparación de ejecución en el puente, sin costes de adquisición

| Semilla | Sin memoria U | Global U | Contextual U | Sobrecoste vs sin memoria | Ahorro vs global U | Cobertura |
|---|---:|---:|---:|---:|---:|---:|
| 60332 | 485.838.678 | 619.306.256 | 486.064.716 | 0.046525% | 133.241.540 | 6/6 en cada modalidad |
| 60336 | 282.170.702 | 407.962.091 | 282.475.070 | 0.107867% | 125.487.021 | 6/6 en cada modalidad |
| 60348 | 543.316.970 | 706.189.309 | 543.574.340 | 0.047370% | 162.614.969 | 6/6 en cada modalidad |

Todos los valores sin memoria y global reproducen los controles de A.2. Hay 18/18 tareas observacionalmente consistentes por modalidad, no 18/18 de verdad oculta. La biblioteca contextual no activa ninguna macro en las 18 tareas. Se cumple el objetivo operativo de <0,5% de sobrecoste en las tres semillas. No se cumple la condición original de igualar o mejorar sin memoria de forma estricta, ni de retener la ganancia previamente observada en 60332.

### 4.2. Evidencia previa de la guardia

| Semilla | Macro probada | Activaciones en val | Ahorro positivo/activas | Ahorro total de val U | Decisión |
|---|---|---:|---:|---:|---|
| 60332 | `abs_1` | 1/6 | 0/1 | -11.562.401 | Rechazo |
| 60336 | `abs_0` | 1/6 | 0/1 | -9.807.913 | Rechazo |
| 60348 | `abs_0` | 2/6 | 1/2 | -4.071.533 | Rechazo |

En 60332 la macro unaria antes beneficiosa en puente tiene una activación en val con pérdida de 11.322.666 U. En 60336 la binaria pierde 9.258.588 U en su única activación de val. En 60348 hay una activación que ahorra 9.698.577 U y otra que pierde 13.578.322 U. La guardia no puede inferir, de esos seis episodios, que la macro de 60332 sí habría sido beneficiosa en otro banco. Ese falso negativo diagnóstico es una consecuencia real de la abstención conservadora, no debe ocultarse ni corregirse con etiquetas de transferencia.

### 4.3. Contabilidad D/M y coste de evidencia

| Semilla | D U | Guardia U | M activación U | Sobrecoste directo U | Balance neto U vs sin memoria | Balance neto U vs global |
|---|---:|---:|---:|---:|---:|---:|
| 60332 | 28.275.915 | 325.092.967 | 118.614 | 226.038 | -353.594.920 | -191.851.427 |
| 60336 | 29.047.205 | 304.481.187 | 152.184 | 304.368 | -333.832.760 | -178.994.166 |
| 60348 | 31.167.202 | 272.318.079 | 132.042 | 257.370 | -303.742.651 | -109.703.110 |

La ecuación utilizada es ahorro bruto de ejecución menos mantenimiento y descubrimiento. El guard se imputa en `other_maintenance_U` para no omitirlo; conceptualmente es un coste adicional de adquisición/validación, no mantenimiento recurrente por episodio. Si se reclasifica como D ampliado, el neto no cambia. El coste de activación forma parte del U de ejecución y se descuenta una sola vez. Los costes de comparar en val se cuentan íntegramente (la referencia y el candidato); en las tres semillas suman 901.892.233 U. El coste operativo directo de abstenerse es de 226.038, 304.368 y 257.370 U por seis tareas respectivamente; M de activación es solo una parte del coste residual. La biblioteca global comparte el descubrimiento de las mismas propuestas, por lo que D cancela en esa comparación pero no la prueba contextual adicional. La memoria contextual gana a global en ejecución y pierde frente a global al cargar el coste de evidencia durante este horizonte corto.

El flujo de adquisición real se ejercitó aparte en el corpus de 60336: `contextual_acquisition_step` propuso `abs_0` y la guardia la rechazó, con 321.280.530 U en total. Se retorna exactamente la biblioteca inicial. Esta ejecución independiente usa una biblioteca propuesta distinta (una macro, no dos), por eso el coste no coincide exactamente con la prueba de memoria anterior. No se suma dos veces al experimento principal.

### 4.4. Interpretación

La aridad y el ajuste observacional son insuficientes para pronosticar productividad; la comprobación empírica es más fiable a corto plazo pero mucho más cara que D. En tres semillas no se amortiza ninguna propuesta con la regla elegida. No se puede deducir de esta muestra que ninguna macro objeto sea productiva en w=3–4. En particular existe el caso beneficioso previo de 60332. La hipótesis de un techo económico del sustrato es razonable, pero no se ha demostrado una imposibilidad general. La evidencia sí justifica no seguir sintonizando `gain` ni optimizar para estas semillas.

## 5. Perfil lógico del microensayo A.2 original

Se instrumentaron envoltorios de llamadas en `meta_search` y `productivity_assay` que solo leen el Ledger, registrando diferencia de U y estado final. La reproducción coincide con el coste anterior de 2.999.998.492 U. Las dos ramas fueron idénticas. Por rama:

| Etapa | U | Estado |
|---|---:|---|
| inc_dev | 282.530.541 | completed |
| inc_val | 347.716.528 | completed |
| extracción conflictos | 12.680.508 | completed |
| expansión meta depth 2 | 53.887.447 | completed |
| candidato dev | 107.463.533 | completed |
| candidato val | 76.746.902 | truncated |
| puente | 599.999.290 | truncated |
| Otros costes de aprendizaje (residuo) | 18.974.497 | Registrados en Ledger, no asignados a un wrapper |

Los dos bancos incumbentes consumen 630.247.069 U (70,03% de los 900 M de aprendizaje). La expansión meta a profundidad 2 supone 53.887.447 U (5,99%). Se agotó el presupuesto antes de completar la primera validación candidata; no se llegó a adquisición. El puente también truncó. No es adecuado sacrificar expresividad depth=2 para remediar el gasto dominante.

## 6. Microensayo reducido: primer diagnóstico ancestral

| Rama | Aprendizaje U | Adquisición U | Puente U | Estado |
|---|---:|---:|---:|---|
| reference | 299.999.658 | 0 | 204.997.144 | Aprendizaje y puente truncados; sin adquisición |
| candidate | 299.999.658 | 0 | 204.997.144 | Aprendizaje y puente truncados; sin adquisición |

Total 1.009.993.604 U: cabe dentro del cap solo porque trunca, por tanto no es un ensayo válido. El perfil reducido repite 127.590.678 U en inc_dev, 128.698.450 U en inc_val, 27.041.871 U en expansión meta y 16.668.659 U en otros costes por rama. Antes de evaluar ningún candidato se alcanza el techo de aprendizaje. `assay_complete=false`, `informative=false`.

Una sonda posterior por tarea sobre los mismos prefijos, sin cambiar sus IDs ni elegir tareas favorables, midió 0/4 consistentes para el ancestro con 150 expansiones (tanto refinamiento 40 como 0). Con 100 expansiones sigue 0/4. En puente, 350 expansiones cuestan 280.551.378 U en dos evaluaciones individuales y dan 1/2 consistentes; 250 expansiones cuestan 217.003.147 U y mantienen 1/2. Son evaluaciones individuales, con coste de preparación separado: no se confunden con una llamada bancaria ni se usan para seleccionar muestras. El gasto en puente supera los 205 M de la reserva. Quitar el refinamiento no soluciona el caso. Estos resultados no autorizan bajar el presupuesto hasta obtener un éxito formal con cobertura nula.

## 7. Microensayo reducido: diagnóstico con resolutor histórico

Se fijó un segundo diagnóstico, después del anterior, usando como estado S el resolutor `F_escape/60332/G20`. Referencia y candidato parten de los mismos componentes objeto; el candidato cambia únicamente la ranura `library` a `gain`. Los bancos, cap, profundidad, límite de evaluaciones y reservas se conservan. Se completó el aprendizaje, se ejecutó la extracción/admisión de conocimiento sobre el corpus interno y se completó el puente. Se repitió el ensayo después de añadir las banderas diagnósticas, con resultados numéricos idénticos.

| Rama | Aprendizaje U | Adquisición U | Puente U | Evaluaciones candidatas | Consistencia puente |
|---|---:|---:|---:|---:|---:|
| reference | 272.411.449 | 653.652 | 77.434.686 | 1 | 2/2 |
| candidate | 272.411.449 | 653.652 | 77.434.686 | 1 | 2/2 |

Total exacto: **700.999.574 U**, 58,4166% del techo conjunto de 1.200 M U y 10,7846% del presupuesto generacional. Contadores: 32.764 vm_steps, 1.774.940 obs_ops y 31.614 qf_lia_ops; la tarifa cuadra al dígito. El coste de comparación registrado es 0 U, sin eventos lógicos medidos adicionales. No se promociona ninguna política objeto. Cada corpus interior tiene dos AST y produce un candidato ternario con MDL -3 que no llega a propuesta admitida. No hay macro nueva, ni diferencia de coste/cobertura entre mecanismos. `assay_complete=true`, `informative=true` indica viabilidad de evaluación no trivial, **no** que exista ventaja causal o adquisición efectiva.

Los subledgers de aprendizaje, adquisición y puente son independientes por rama y cobran al mismo Ledger padre. Las reservas no son saldos nuevos adicionales. Si una evaluación se trunca, el resultado no puede interpretarse como ventaja de un mecanismo. El diagnóstico ancestral permanece registrado como fallo. La evidencia positiva se limita a este estado real; falta demostrar que el perfil sea utilizable durante el arranque de una campaña y con biblioteca retenida no vacía. La evidencia se aplica al puente posterior a la adquisición; aún no se propaga a todo el aprendiz interior con biblioteca preexistente.

## 8. Validación técnica

| Comprobación | Resultado |
|---|---|
| `test_G2_A3.py` | 7/7 |
| Suites dirigidas A.1 y A.2, en espacio de escritura aislado | 12/12 |
| Paridad `F_bridge/60332/G0` | 6.257.793.564 U y digest idénticos |
| Paridad `F_escape/60332/G0` | 6.257.793.605 U y digest idénticos |
| DAG de módulos | 27 nodos, 104 aristas, sin adiciones, eliminaciones ni ciclos |
| Manifiesto base | 398/401 idénticos; solo tres fuentes modificados |

Las pruebas cubren abstención por defecto optativa, activación con evidencia positiva de fixture (no resultado científico), invalidación de identidad, separación de la ruta de prueba de val, invariancia ante cambio de etiquetas ocultas, contabilidad exacta de eventos, reconstrucción de selección por auditoría, guardia real sobre corpus de 60336, y clasificación fail-closed de ambos ensayos. Los hashes de paridad se registran en los JSON `off_F_bridge` y `off_F_escape`. No se ha ejecutado la regresión histórica integral 156+G2, ni se ha agregado `memory_mode` a `RSIConfig` o a los checkpoints de producción: deben ser parte de Fase B/C, no se dan por hechos. No se reejecutaron los cuatro trasplantes externos de A.2; sus archivos se conservan intactos.

## 9. Dictamen y decisión estratégica

| Condición | Dictamen |
|---|---|
| Abstención: sobrecoste recurrente <0,5% en tres semillas | PASS |
| Admisión que impide retener/activar macro dañina de 60336 | PASS en flujo diagnóstico |
| Ahorro neto D+M+guard frente a no memoria | FAIL 0/3 |
| Ensayo real completo <=1,2 B U, con cobertura positiva | PASS en instantánea evolucionada; FAIL en ancestro |
| Adquisición productiva dentro de ensayo | No demostrada |
| Ventaja causal segundo orden | No demostrada |
| Gate 2 original | No evaluable; no se abre Fase B ni Fase 2.5 automáticamente |

Se recomienda separar la seguridad operacional de la memoria (daño recurrente acotado y posibilidad de abstención) de la hipótesis científica de amortización objeto. Los datos no avalan la amortización en el horizonte de seis tareas, y el guard empírico puede ser más caro que la síntesis. Mantener el mecanismo contextual como capacidad optativa con abstención conservadora, registrar todo D/M, evitar la reevaluación íntegra de bancos cuando una macro no sería visible y no forzar su adquisición. Priorizar un microensayo con mecanismos de alcance generacional (`hindsight`, `meta_queue`, `mabs_k`), donde la reutilización no depende de activar una producción de circuito en un episodio. No hay aún evidencia de que esos mecanismos sí amortizarán su adquisición; ese es el siguiente objeto de contrastación, no una conclusión.

Si se decide flexibilizar la condición de amortización objeto para progresar al ensayo metacognitivo, hacerlo mediante una **enmienda precomprometida explícita**, separando el Gate 2 original (que permanece sin satisfacer) de un criterio nuevo de viabilidad/causalidad meta. Mantener referencias `F_escape`, el control `G2_frozen_meta`, bancos externos, presupuestos y pruebas de no regresión; no reclamar cierre de Gate 2 mediante una modificación retroactiva del objetivo.

## 10. Reproducción y archivos

Desde el directorio extraído, con Python y la biblioteca estándar:

```bash
sha256sum -c SHA256SUMS_G2_A3.txt
python3 -B diagnostics/profile_G2_A3.py
python3 -B diagnostics/profile_G2_A3.py --reduced
python3 -B diagnostics/run_G2_A3_memory.py --seed 60332
python3 -B diagnostics/run_G2_A3_memory.py --seed 60336
python3 -B diagnostics/run_G2_A3_memory.py --seed 60348
python3 -B diagnostics/run_G2_A3_assay_verified.py
python3 -B diagnostics/run_G2_A3_assay_snapshot_verified.py
python3 -B diagnostics/test_G2_A3.py
python3 -B diagnostics/test_G2_A3_legacy_isolated.py
python3 -B diagnostics/verify_G2_off.py F_bridge
python3 -B diagnostics/verify_G2_off.py F_escape
```

La verificación de integridad se hace antes de ejecutar scripts que generan registros en `logs/G2_A3`. Conservar una copia original del paquete si se reejecutan. `diagnostics/verify_G2_A3_integrity.py` compara con el ZIP de A.2 situado en el directorio padre. Las evidencias y sus precompromisos están en `logs/G2_A3`; el diff de fuentes en `DIFF_G2_A2_TO_A3.patch`. Los scripts `*_verified.py` generan los registros definitivos con banderas de validez. El archivo `profile.json` es la medición inicial anterior a la modificación; `profile_reduced.json` mide el primer perfil reducido. El manifiesto histórico se conserva como evidencia, por lo que se esperan tres cambios al verificarlo directamente contra fuentes nuevos: usar el nuevo manifiesto para la integridad del entregable.

**Conclusión:** abstención operacional resuelta en las tres semillas; viabilidad de microensayo resuelta condicionalmente para un resolutor evolucionado; amortización, adquisición real productiva y Gate 2 no demostrados. No se ha abierto población G2.
