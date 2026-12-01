# RSI-R-3.0-Core — Sprint 2: microcierre A.1/A.2



**Estado: NO-GO para Fase B. Gate 2 no evaluado.** Se ejecutaron exclusivamente ensayos diagnósticos; ninguna campaña G2 poblacional, ninguna semilla reservada.



## 1. Base y protocolo

Base: `RSI_R_3_0_Core_Sprint2_G2_preflight_COMPLETO.zip`, SHA-256 `295bb7e19968e2eb2ca99ce2164296561ffcd81ca3b1854c826aae59f3a2ab37`. Antes de modificar: 373/373 hashes verificados. Al cierre: 370/373 archivos idénticos y tres cambios deliberados; se conservan los logs y registros originales. Protocolo adjunto en `PROTOCOL_G2_CLOSURE.md`. Las tarifas F0-events-v3 (576, 373, 635), las cuotas poblacionales 6,5 B / 72 B U y Gate 1 no se modificaron.



## 2. A.1 — Contrato de activación

Se eligió antes de las tres ejecuciones el perfil genérico de proyecciones de aridad máxima 2 autorizado por el protocolo. Se eliminó `n-m` del máximo gratuito de variables, conservando las dos constantes. Se cobra una operación observacional por inspección de cada macro; las de aridad superior se registran con `projection_arity_cap`, sin enumerar sus proyecciones ni invocar el scorer. No se eliminan del catálogo retenido o del cierre ejecutable. Sin nombres de operadores en la decisión. El script original se parametrizó restringiendo semillas a 60332, 60336, 60348 y escribiendo en `logs/G2_A1`, sin sobrescribir el preflight. El scorer de este ensayo sigue siendo la política externa `V(gain)`, igual a la del preflight; no es una política adquirida.



| Semilla | Sin memoria U | Global U | Contextual U | D | M (activación) | Neto vs sin memoria |

|---|---:|---:|---:|---:|---:|---:|

| 60332 | 485.838.678 | 619.306.256 | 455.572.403 | 28.275.915 | 781.534 | 1.990.360 |

| 60336 | 282.170.702 | 407.962.091 | 322.751.682 | 29.047.205 | 2.259.360 | -69.628.185 |

| 60348 | 543.316.970 | 706.189.309 | 582.757.200 | 31.167.202 | 808.017 | -70.607.432 |



Todas las modalidades: 6/6 consistentes en cada semilla. A.1 exige igualar o reducir U frente a no memoria y conservar ventaja frente a global. Solo 60332 cumple ambos agregados. En las otras dos semillas, la ventaja frente a global no equivale a amortización. La diferencia respecto a no memoria incluye ya M; el neto resta D una vez. No se extrapola a transferencia ni se ajustan umbrales a estos resultados.



### 2.1 Resultados por episodio

| Semilla | ID | Sin memoria | Global | Contextual | Activación U | Visibles | Δ contextual − sin memoria |

|---|---|---:|---:|---:|---:|---|---:|

| 60332 | `15897ffe9db7d584` | 49.974.016 | 37.482.520 | 31.811.530 | 138.959 | abs_1 | -18.162.486 |

| 60332 | `40692a06630886f2` | 40.898.539 | 74.622.892 | 41.042.347 | 125.904 | — | 143.808 |

| 60332 | `dc2b7c31536ca005` | 188.140.929 | 197.757.810 | 188.284.737 | 125.904 | — | 143.808 |

| 60332 | `2a9bfe2c7061b35f` | 124.697.562 | 160.363.466 | 112.018.541 | 138.959 | abs_1 | -12.679.021 |

| 60332 | `92c7c5b80dc6090b` | 39.535.013 | 71.861.504 | 39.678.821 | 125.904 | — | 143.808 |

| 60332 | `e1a492a6f3d33fa8` | 42.592.619 | 77.218.064 | 42.736.427 | 125.904 | — | 143.808 |

| 60336 | `08bda9c7d05b2f1a` | 51.194.216 | 73.184.705 | 63.497.144 | 387.377 | abs_0 | 12.302.928 |

| 60336 | `8b71d959b06468cc` | 40.293.170 | 59.500.041 | 40.684.277 | 365.743 | — | 391.107 |

| 60336 | `0d5df4f6b1b274e1` | 71.894.431 | 101.513.558 | 72.285.538 | 365.743 | — | 391.107 |

| 60336 | `b5034d5a80a98516` | 46.792.412 | 72.045.195 | 59.430.931 | 387.377 | abs_0 | 12.638.519 |

| 60336 | `7676a953d37d3829` | 65.248.435 | 90.265.574 | 79.714.647 | 387.377 | abs_0 | 14.466.212 |

| 60336 | `613aa691de9ec5a3` | 6.748.038 | 11.453.018 | 7.139.145 | 365.743 | — | 391.107 |

| 60348 | `2c92378c65a3407f` | 37.599.531 | 66.816.308 | 56.704.656 | 141.197 | abs_0 | 19.105.125 |

| 60348 | `d8b9218cc2a920b1` | 41.660.979 | 73.887.818 | 41.810.009 | 128.142 | — | 149.030 |

| 60348 | `efa4eb1387a597dd` | 79.049.848 | 118.849.017 | 79.198.878 | 128.142 | — | 149.030 |

| 60348 | `d8aeba8e36e2f7d5` | 248.252.570 | 278.698.842 | 244.181.339 | 141.197 | abs_0 | -4.071.231 |

| 60348 | `19c67c1d02ca3c05` | 91.641.059 | 89.140.470 | 115.600.305 | 141.197 | abs_0 | 23.959.246 |

| 60348 | `f7b7ca540956f25b` | 45.112.983 | 78.796.854 | 45.262.013 | 128.142 | — | 149.030 |



En 60332, la macro unaria se activa con ganancia 416/1000 en 15897ffe9db7d584, y el coste cae de 49.974.016 a 31.811.530 U; también ahorra en 2a9bfe2c7061b35f. En 60336 las tres activaciones binarias encarecen las tres tareas. En 60348, la misma macro unaria ahorra en una tarea y encarece otras dos. Incluso las tareas sin macro visible soportan mantenimiento de selección. La aridad es un control de explosión, no una estimación suficiente de productividad. La asociación de gain con coste no es monotónica: en 60348 dos activaciones con gain=166 tienen signos opuestos de ahorro. Por ello no procede definir un umbral de gain con estas tres semillas y proclamarlo generalizable.



## 3. A.2 — Trasplante externo

Se copió el script de preflight a `diagnostics/transplant_G2_A2.py`. Se aumentó únicamente la cuota puente por brazo de 750 M a 2.500 M U según protocolo; se conservan task_budget=150, bridge_budget=900, aprendizaje 850 M, profundidad 2, meta_budget=40, meta_limit=24 y max_evals=3 del diagnóstico anterior. Se empleó un padre externo de 14 B U, que no es el presupuesto poblacional ni una autorización de aumento de cuota. Misma semilla y mismos bancos que en el preflight, sin nuevas reservas.



| Brazo | U aprendizaje | U puente | Consistentes | Promoción objeto |

|---|---:|---:|---:|---|

| AA | 765.010.407 | 1.268.917.184 | 4/6 | True |

| AE | 765.009.425 | 1.268.917.184 | 4/6 | True |

| EA | 567.761.540 | 812.411.087 | 6/6 | False |

| EE | 567.701.624 | 812.411.087 | 6/6 | False |



4/4 brazos completos, 0 truncamientos puente. Padre: 6.828.139.538 U. AA/AE producen la misma cobertura y el mismo coste puente; EA/EE también. La diferencia de aprendizaje de AE/EE no constituye ventaja demostrada del mecanismo. Se trata de un estado F_escape, no de un mecanismo G2 adquirido. Los bancos son los del diagnóstico precedente (no un nuevo trasplante confirmatorio).



## 4. A.2 — Microensayo interno

Nuevo `diagnostics/run_G2_A2_assay.py`: 60332, 3+3 tareas w=3 con sal nueva, excluidas tablas de dev/val/held de G0 y entre bancos; 3 tareas puente w=4 disjuntas de val_bridge y transfer de G0. La provisión se realiza fuera del aprendiz; sus reglas no consultan filas ocultas para decidir. No se ha certificado disjunción respecto a todas las futuras generaciones. Cuotas por rama 900 M aprendizaje y 600 M puente, task_budget=300, bridge_budget=500, meta_budget=40, max_evals=3, profundidad 2. Padre 6,5 B. Referencia ancestral y candidato con ranura library = gain (externo).



| Rama | Aprendizaje U | Puente U | Aprendizaje devuelto | Puente | Adquisición |

|---|---:|---:|---|---|---|

| reference | 899.999.956 | 599.999.290 | False | Truncado; cobertura desconocida | no_completed_learning |

| candidate | 899.999.956 | 599.999.290 | False | Truncado; cobertura desconocida | no_completed_learning |



Padre 2.999.998.492 U, suma exacta de subcuentas. El evento denegado en aprendizaje fue obs_ops=1; el del puente obs_ops=3. Ambas ramas llegaron al límite sin resultado de aprendizaje completo; la adquisición no se ejecutó dentro del microensayo y no existe comparación de productividad. No interpretar cobertura desconocida como cero. No se elevó la cuota a posteriori. Una limitación estructural es que la reserva/captura transaccional del lote en evolve_policy no protege por sí sola todas las fases anteriores a la evaluación de candidatos; el ensayo no localiza todavía la instrucción exacta que originó el primer agotamiento.



### 4.1 Adquisición real: implementación y prueba aislada

Se añadió `contextual_acquisition_step` a productivity_assay.py. Recoge exclusivamente términos consistentes del corpus dev de la rama; ejecuta extract_task_candidates y score_and_admit, propone hasta una macro, recertifica mediante add_task_candidate, contrasta biblioteca de referencia y propuesta sobre val con active_limit, exige preservación de cobertura/Occam, U estrictamente menor y no incremento de expansiones. El criterio estricto de U en val es una decisión provisional de diagnóstico, no una guardia productiva precomprometida. Todo el trabajo se contabiliza en el SubLedger de aprendizaje; si se trunca, se conserva la biblioteca de entrada. `acquire_library=True` habilita oportunidad simétrica para ambas ramas. No se altera la ruta por defecto.

Prueba independiente `run_G2_A2_acquisition_probe.py`: corpus real de 24 términos de 60332 G20; 6 candidatos, propuesta ['abs_0'], resultado contextual_val_rejected. D de propuesta 16.533.110 U, coste total 278.786.937 U. U de referencia en val 131.058.095 y candidata 131.168.876. Expansiones idénticas (509). No se promueve. La prueba ejercita la adquisición, pero no sustituye el ensayo interno fallido: el corpus se obtuvo históricamente, no por el aprendiz contrafactual actual.



## 5. Validación y trazabilidad

Pruebas dirigidas: 8/8 test_G2_memory_A1.py (incluye nuevo test de baseline positivo, exclusión ternaria, auditoría contextual y no fuga); 4/4 test_G2_assay_A2.py (conserva los cuatro casos anteriores, escritura en directorio nuevo). Primer pase de memoria 7/8: el test esperaba orden por puntuación, pero visible_productions conserva el orden del catálogo; se corrigió esa expectativa, preservando el log inicial. No se debilitó el límite de aridad. DAG: 27 módulos, 104 aristas, +1 productividad_assay → stitch, cero eliminadas, acíclico. No se introdujeron dependencias externas. No se ejecutó la regresión integral de Fase C ni se repitieron las paridades históricas sobre esta versión. Los logs históricos no acreditan esta versión.



Archivos originales modificados:

- `./diagnostics/run_G2_memory_preflight.py`

- `./rsi_r_2/contextual_memory.py`

- `./rsi_r_2/productivity_assay.py`



Nuevos scripts, resultados JSON completos, logs y protocolo en el paquete. No se modificaron rsi.py, meta_search.py, campaign.py, checkpoint_manager.py ni run_capped_population.py. Los brazos G2 no están registrados.



## 6. Dictamen y siguiente intervención

| Requisito | Estado |

|---|---|

| A.1 corrección baseline y aridad | Implementado, validación mecánica verde |

| A.1 ahorro frente a no memoria en 3 semillas | NO-GO (1/3) |

| A.2 trasplante externo completo | 4/4 |

| A.2 microensayo interno con cobertura >0 | NO-GO: 2/2 truncados |

| A.2 adquisición dentro de microensayo completo | Pendiente; prueba aislada sí |

| Fase B/C/D, Gate 2 | Bloqueados/no evaluados |



No cabe resolver A.1 reduciendo arbitrariamente el espacio de expresiones. El resultado orienta a estimar el coste marginal de activación usando episodios reales de aprendizaje, con evidencia de ahorro observacional fuera de muestra y abstención cuando no hay evidencia positiva. Se debe distinguir coste de la activación del coste de ramificación y coste de descubrimiento. Para A.2, instrumentar costes por etapa y cerrar un microensayo con reserva explícita del puente antes de congelar nuevas cuotas; dos ramas de 1,5 B U ya consumen hasta 3 B U de una generación de 6,5 B. No hay justificación aún para aumentar sus cuotas sin comprobar el saldo que necesita el resto de meta_search. Estas son propuestas, no cambios implementados. Mantener congeladas las 80 campañas y las reservas de semillas. Fase 2.5 no autorizada.



## 7. Reproducción

Trabajar en copia del ZIP; verificar primero el manifiesto nuevo. Los diagnósticos regeneran exclusivamente logs de sus propios directorios. Los scripts originales se conservan salvo la parametrización de memoria.

```bash
sha256sum -c SHA256SUMS_G2_A_MICROCLOSE.txt
for s in 60332 60336 60348; do python3 -B diagnostics/run_G2_memory_preflight.py --seed "$s"; done
python3 -B diagnostics/run_G2_A2_assay.py
python3 -B diagnostics/transplant_G2_A2.py
python3 -B diagnostics/run_G2_A2_acquisition_probe.py
python3 -B diagnostics/test_G2_memory_A1.py
python3 -B diagnostics/test_G2_assay_A2.py
```
