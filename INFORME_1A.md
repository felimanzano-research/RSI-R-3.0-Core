# RSI-R-3.0-Core — Fase 1.A: informe de verificación aislada de U

**Fecha:** 30 de noviembre de 2026  
**Estado:** NO-GO técnico provisional del paso 1.A; Gate 1 no evaluado.  
**Línea base:** F.0 y F.0-AH, sin modificación del núcleo.

## 1. Objetivo y alcance

El protocolo operativo F.1–F.3 exige validar la relación entre el coste lógico y la CPU física en condiciones aisladas antes de imponer cuotas comunes o desarrollar las compuertas. Este informe reconstruye los resultados desde los JSON y scripts originales de la copia de trabajo `phase1_F_checks`. No constituye una nueva campaña evolutiva: contiene cinco reproducciones de transiciones congeladas, seis mediciones de un banco tipo puente y dos reproducciones de cargas de calibración originales (13 mediciones en total).

Las 40 campañas A/H anteriores, correspondientes a 800 generaciones, permanecen congeladas. Solo se emplearon semillas diagnósticas 60332, 60342 y 60350; no se utilizaron semillas piloto o confirmatorias.

## 2. Integridad y pruebas

| Comprobación | Resultado |
|---|---:|
| Manifiesto F.0 | 245/245 |
| Manifiesto A/H | 344/344 |
| Pruebas específicas F.0 | 8/8 |
| Regresión histórica completa en una única ejecución | Pendiente |
| Nuevas campañas F | 0 |

Las ocho pruebas F.0 verifican arquitectura, invariancia a etiquetas ocultas, separación de reservas, paridad LIA, ámbitos anidados, conservación del padre ante reinicio local, contabilización de eventos rechazados y límites locales de fuel. Tiempo registrado: 2,306 s. No se repitieron las 122 pruebas históricas durante esta comprobación. Tampoco se implementó aún el verificador A/H en streaming solicitado en el paso 1.A.

## 3. Protocolo de medición precomprometido

Se mantuvo `F0-events-v3`, con $U=576V+373O+635L$, donde V son pasos VM, O operaciones observacionales/estructurales instrumentadas y L operaciones QF_LIA. No se ajustaron pesos, cuotas ni reglas de promoción. SHA-256 de la calibración: `11bab7db79e173c4080c45bdc368faf06501591aaf51ebdfa75671c2d6eb2403`.

Se utilizó un único proceso fijado a CPU 0, con `time.process_time_ns()`. Para las reproducciones generacionales se descontó la CPU de provisión de bancos, como en F.0. El banco puente se construyó fuera de la medición. La regla de decisión literal, fijada antes de observar los resultados, es $|\overline{U/cpu_{ns}}-1|\leq 0.25$ en el lote puente. Se informa también del error relativo absoluto medio, que coincide aquí con el sesgo porque los seis cocientes son inferiores a uno.

El banco de diagnóstico contiene seis tareas de anchura 4 bajo contrato `hybrid`, con sal `val_bridge_v1:60332`, excluyendo tablas de los bancos de la semilla en G0. Se comparan la política ancestral y la política H de G10, tres repeticiones por política, 900 expansiones por tarea, refinamiento anytime 80 y sin materialización de trazas. No se ha implementado el banco de promoción F.2 ni demostrado todavía su disjunción en las veinte semillas.

## 4. Reproducciones de generaciones

G1 corresponde al índice interno 0. Las transiciones se reconstruyeron desde la política, biblioteca, archivo y corpus de la generación anterior; no se regeneró el linaje entero. Se desactivó la evaluación de reservas en estos ensayos.

| Brazo / semilla / generación | VM | Observación | QF_LIA | Exp. objeto | Exp. meta | U | CPU (s) | U/CPU ns | Paridad conjunta |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| A_R21_no_stitch / 60332 / G1 | 65,463 | 5,464,305 | 16,131 | 5,071 | 6 | 2,086,135,638 | 4.497619 | 0.463831 | No |
| A_R21_no_stitch / 60332 / G10 | 144,444 | 11,546,665 | 16,131 | 10,944 | 21 | 4,400,348,974 | 9.672683 | 0.454925 | Sí |
| H_E1_no_stitch / 60332 / G2 | 168,073 | 6,170,204 | 425,333 | 5,715 | 477 | 2,668,382,595 | 5.484995 | 0.486488 | Sí |
| H_E1_no_stitch / 60332 / G10 | 200,016 | 8,463,459 | 528,448 | 6,620 | 447 | 3,607,643,903 | 7.938872 | 0.454428 | Sí |
| H_E1_no_stitch / 60342 / G19 | 89,396 | 7,127,344 | 26,501,615 | 6,566 | 438 | 19,538,516,933 | 15.003529 | 1.302261 | Sí |

### 4.1. Discrepancia A/60332/G1

El valor histórico es 2.086.142.725 U; el reproducido, 2.086.135.638 U. Diferencia: −7.087 U, exactamente −19 operaciones observacionales × 373. Los pasos VM, operaciones LIA y expansiones coinciden. El contador observacional histórico era 5.464.324 frente a 5.464.305. La diferencia relativa es aproximadamente −0,000340 %. El indicador conjunto de paridad es falso; por sí solo no certifica la igualdad de política en esa transición. La causa concreta no se ha aislado. No debe descartarse una diferencia de inicialización o caché sin prueba.

Las cuatro transiciones restantes presentan paridad exacta conjunta de contadores y política. En particular, el pico H/60342/G19 reproduce 19.538.516.933 U y 26.501.615 operaciones LIA. Esta carga tiene un cociente mayor que uno, al contrario que las cuatro cargas ordinarias.

## 5. Banco puente aislado

| Política | Repetición | VM | Observación | QF_LIA | Exp. objeto | Exp. meta | U | CPU (s) | U/CPU ns |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| ancestor | 1 | 65,609 | 6,739,348 | 0 | 5,400 | 0 | 2,551,567,588 | 7.340802 | 0.347587 |
| ancestor | 2 | 65,609 | 6,739,348 | 0 | 5,400 | 0 | 2,551,567,588 | 6.450863 | 0.395539 |
| ancestor | 3 | 65,609 | 6,739,348 | 0 | 5,400 | 0 | 2,551,567,588 | 5.574443 | 0.457726 |
| H_G10 | 1 | 14,514 | 1,276,158 | 0 | 1,177 | 0 | 484,366,998 | 1.041761 | 0.464950 |
| H_G10 | 2 | 14,514 | 1,276,158 | 0 | 1,177 | 0 | 484,366,998 | 1.027767 | 0.471281 |
| H_G10 | 3 | 14,514 | 1,276,158 | 0 | 1,177 | 0 | 484,366,998 | 1.057668 | 0.457958 |

Media de cocientes: 0.432506798. Sesgo absoluto: 56.7493 %. Error absoluto relativo medio: 56.7493 %. **No supera el umbral del 25 %.**

IDs de las seis tareas: `15897ffe9db7d584`, `40692a06630886f2`, `dc2b7c31536ca005`, `2a9bfe2c7061b35f`, `92c7c5b80dc6090b`, `e1a492a6f3d33fa8`.

Los contadores de cada política permanecen idénticos entre sus tres repeticiones, mientras que los tiempos de CPU varían. Esto acredita repetibilidad lógica para estas dos cargas, no exactitud física. La muestra contiene solo dos políticas y un banco: las tres repeticiones no son tres semillas independientes.

| Política | U (constante) | CPU media (s) | CPU mín–máx (s) | Cociente medio |
|---|---:|---:|---:|---:|
| ancestor | 2,551,567,588 | 6.455369 | 5.574443–7.340802 | 0.400284 |
| H_G10 | 484,366,998 | 1.042399 | 1.027767–1.057668 | 0.464730 |

## 6. Reproducción de las cargas originales de calibración

La plataforma de F.0 fue AMD EPYC 9V74; la de esta verificación, Intel Xeon Platinum 8573C (Python 3.13.5). Se reprodujeron las cargas `bank-w4-ancestor` y `bank-w4-occam` de la semilla diagnóstica 60350, con sal `F0-cal:60350`, seis tareas, anchura 4, presupuesto 500 y refinamiento 80. Se conservaron los pesos originales.

| Carga | VM | Observación | QF_LIA | Exp. objeto | U | CPU original (s) | CPU actual (s) | Cambio CPU | Ratio original | Ratio actual |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| ancestor | 40,396 | 4,179,948 | 0 | 3,000 | 1,582,388,700 | 2.072126 | 3.866234 | +86.58% | 0.763655 | 0.409284 |
| occam | 176,600 | 1,814,257 | 0 | 1,470 | 778,439,461 | 0.984447 | 1.693358 | +72.01% | 0.790738 | 0.459702 |

Ambas cargas conservan exactamente los tres contadores ponderados. Los resultados son compatibles con diferencias de plataforma y condiciones de ejecución; no identifican causalmente cuánto corresponde a microarquitectura, frecuencia, caché, virtualización o interferencia de otros procesos. No es válido aplicar un único multiplicador a todos los eventos: la carga extrema LIA exhibe un patrón diferente.

## 7. Interpretación y límites

1. U es un contador determinista ponderado, no una unidad física universal. Su utilidad como límite lógico común es distinta de su validez predictiva de CPU.
2. El fallo del umbral puente está demostrado en la plataforma actual. No permite afirmar que la calibración original fuese incorrecta en su plataforma de referencia.
3. La diferencia entre cargas observacionales y LIA advierte que una desviación de escala global no explica toda la heterogeneidad.
4. No se realizó una nueva regresión de pesos ni una validación independiente completa. Las identidades de la fórmula de U sí se han recalculado para las 13 mediciones de este informe, sin discrepancias.
5. No se han ejecutado ensayos de F.1–F.3 ni evaluado estabilidad, cobertura o no inferioridad bajo cuotas.

## 8. Corrección del comando y plan de continuación

El protocolo fija 6.500.000.000 U por generación y 72.000.000.000 U por campaña. Su comando de ejemplo omite un cero en la cuota acumulada (`7200000000`). El valor coherente es `72000000000`. No se aplicó aún ninguna de esas cuotas.

La decisión recomendada es preservar v3 y su manifiesto, intentar validar sobre la plataforma de referencia y, si no es posible o no supera el umbral, abrir una calibración versionada v4 con cargas de observación, VM, LIA extrema, generaciones completas y puente. Deberá separar entrenamiento y validación y fijar los criterios antes de medir. Si cambian únicamente los pesos, los registros A/H permiten recalcular U a partir de sus contadores; si cambia la definición de eventos, será necesario comprobar la compatibilidad y posiblemente repetir mediciones. Se deberán revisar las cuotas antes de lanzar F.

| Subpaso | Estado |
|---|---|
| 1.A Integridad y F.0 | Superado |
| 1.A Regresión histórica continua y streaming | Pendiente |
| 1.A Validación física aislada | NO-GO |
| 1.B Truncamiento transaccional | Pendiente |
| 1.C Pareto | No iniciado |
| 1.D Puente y regularización | No iniciado |
| 1.E Guardia Stitch | No iniciado |
| 1.F Matriz 20×20 | No iniciada |
| 1.G Gate 1 | No evaluado |

## 9. Reproducción y trazabilidad

Desde la copia de trabajo extraída del entregable A/H, con los scripts diagnósticos correspondientes disponibles, ejecutar secuencialmente (sin otros trabajadores de la campaña):

```bash
sha256sum -c SHA256SUMS.txt
sha256sum -c SHA256SUMS_F0.txt
python3 -B diagnostics/test_F0.py
for job in 0 1 2 3 4 bridge; do
  taskset -c 0 python3 -B diagnostics/check_isolated_u_ratio.py \
    --job "$job" --out results_F1_checks_replay
done
taskset -c 0 python3 -B diagnostics/check_reference_cpu.py
```

La última orden escribe `results_F1_checks/reference_cpu.json`; para preservar resultados históricos debe ejecutarse en una copia separada. Si CPU 0 no está permitida, usar una CPU válida y documentarla. Los tiempos físicos no son deterministas.

### Archivos de evidencia y SHA-256

| Ruta relativa a `phase1_F_checks` | SHA-256 |
|---|---|
| `results_F1_checks/isolated_0.json` | `fa00284aec04a0aedc888901ce26f88b97d1df27504f80956c50ce030367f085` |
| `results_F1_checks/isolated_1.json` | `c952d7981631918443ff588438fdb0bb644bcd141e11f3e71d3756e0a3dc5497` |
| `results_F1_checks/isolated_2.json` | `67aef52e8dfc7621893f3ddbb2f872df276fab1d8d6fafbbb86fd826ebf20d4c` |
| `results_F1_checks/isolated_3.json` | `5332d005f3735e795dd743afb200450240938c7829ef4ab0729607e02378149b` |
| `results_F1_checks/isolated_4.json` | `df05e37f840d2773b97c9da97b58bcc1637a5c453d8cd1573c4c17048c392369` |
| `results_F1_checks/isolated_bridge.json` | `281772c416a03d3bf6b1da42895dd568539fe6ea5607cfd1d40d2bdf2c231ee3` |
| `results_F1_checks/reference_cpu.json` | `2ac97f86e98513f0ced82dc2182f1e4e7c28eb1ea00019fc04d6f6ebcdb3fe77` |
| `results_F1_checks/isolated_precommit.md` | `d09ef110723b63307397b79eea456771c2d23b70720b93484e20a09abc09231a` |
| `results_F1_checks/isolated_precommit.sha256` | `53d370e8a06b90e3a515832d52210441954ddf6c6832a300aa3e3c9eb7b246d0` |
| `results_F1_checks/test_F0.log` | `65d6cfada68abfdaf431bb12524e076e83a3c35abb8c6d5cf0921534308f020d` |
| `results_F1_checks/hash_AH.log` | `2874022bfb9053f651461598a6623798476fe697aaad8507880e703ae40ba3d9` |
| `results_F1_checks/hash_F0.log` | `1b8b0a90471cf15e701165ae021305350bd014edd545946a27cf9d18c364b2a6` |
| `diagnostics/check_isolated_u_ratio.py` | `50c20167b0f8e63da0cdafcb492300f2322dad95ec146c357790ee5066f6451f` |
| `diagnostics/check_reference_cpu.py` | `939e3b24689eb97a32da11888a09c971a01117ed8b0600df5bb5133078d34b04` |
| `results/calibration_v4/calibration.json` | `11bab7db79e173c4080c45bdc368faf06501591aaf51ebdfa75671c2d6eb2403` |

Este documento es un informe independiente, no un paquete de fuentes o resultados. Se basa en las mediciones conservadas; no se ejecutaron nuevos experimentos para redactarlo.

**Conclusión:** mantener congelada la referencia histórica y detener la progresión experimental en 1.A hasta resolver la validación del coste. No se modifica la meta arquitectónica ni se declara cerrada la Fase 1.
