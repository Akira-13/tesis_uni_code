# Implementación y comparación de estructuras de datos probabilísticas para detectar tráfico de red malicioso en dispositivos IoT

**Universidad Nacional de Ingeniería**
**Asesor:** Manuel Alejandro Quispe Torres
**Estudiante:** Diego Akira García Rojas

---

## 1. Introducción

El Internet de las Cosas (IoT) se ha consolidado como una de las tecnologías de mayor crecimiento de la última década. Según estimaciones de IoT Analytics (2026), el número de dispositivos IoT conectados alcanzó los 21.1 mil millones a finales de 2025 (un crecimiento del 14% respecto al año anterior) y se proyecta que llegue a cerca de 21.9 mil millones en 2026, con una tendencia hacia los 39 mil millones para 2030. Este crecimiento abarca entornos domésticos, corporativos, industriales y Smart Cities.

Sin embargo, este crecimiento no se traduce a un fortalecimiento equivalente en las medidas de seguridad de estos dispositivos. La mayoría operan con restricciones severas de CPU, memoria RAM y energía, lo que limita la implementación de mecanismos de seguridad tradicionales (firmas exactas, tablas hash completas, inspección profunda de paquetes). Esta combinación de alta exposición y bajo poder de cómputo ha convertido a los dispositivos IoT en un vector recurrente para ataques de denegación de servicio (DoS) y denegación de servicio distribuida (DDoS), tanto como herramientas atacantes, como en el caso del botnet Mirai, como los dispositivos víctimas de estos ataques.

Frente a este escenario, las estructuras de datos probabilísticas (Bloom Filter, Counting Bloom Filter, Count-Min Sketch, HyperLogLog, entre otras) se presentan como una alternativa atractiva: permiten resumir grandes volúmenes de tráfico en memoria constante y con operaciones de tiempo O(1), a cambio de una tasa controlada de error (falsos positivos). Este proyecto busca implementar y comparar empíricamente estas estructuras como mecanismo de detección de tráfico malicioso en dispositivos IoT de bajos recursos.

---

## 2. Planteamiento del problema y justificación

Los sistemas de detección de intrusos (IDS) convencionales dependen de estructuras deterministas —como tablas hash completas o listas de flujos activos— para llevar el conteo exacto de paquetes, conexiones o direcciones IP. Este enfoque escala mal en dispositivos IoT: el consumo de memoria crece linealmente con el número de flujos observados, algo inviable en microcontroladores con unos pocos cientos de kilobytes de RAM.

La literatura reciente ha explorado el uso de estructuras probabilísticas para mitigar este problema en distintos niveles de la red. Por ejemplo, se ha propuesto un mecanismo de mitigación de DDoS basado en Bloom Filters livianos para redes IoT centradas en información (ICN-IoT), reduciendo el costo de memoria de detección sin sacrificar precisión ni latencia. En el plano de redes programables, también se ha demostrado que las estructuras tipo sketch (Count-Min Sketch, Bloom Filter) permiten recolectar

---

## 3. Objetivos

### 3.1 Objetivo general

Implementar y comparar estructuras de datos probabilísticas para la detección de tráfico malicioso en dispositivos IoT con recursos computacionales limitados.

### 3.2 Objetivos específicos

- Implementar las estructuras Bloom Filter, Counting Bloom Filter y Count-Min Sketch (y, de forma opcional, HyperLogLog) como mecanismos de conteo/detección de tráfico.
- Definir un algoritmo de detección de ataques basado en frecuencia y/o cardinalidad estimada de direcciones IP y flujos de red.
- Evaluar cada estructura en un entorno con recursos limitados, inicialmente simulado y posteriormente en hardware real (Raspberry Pi y/o ESP32).
- Comparar el rendimiento y la eficacia de las estructuras mediante métricas de precisión (falsos positivos/negativos) y de eficiencia (memoria, tiempo, energía).

---

## 4. Marco teórico y estado del arte

### 4.1 Estructuras de datos probabilísticas

Un **Bloom Filter** es una estructura probabilística de pertenencia a un conjunto: permite responder "posiblemente presente" o "definitivamente ausente" ante una consulta, con una probabilidad controlada de falsos positivos y sin falsos negativos, usando un vector de bits y varias funciones hash independientes. No admite eliminación de elementos ni el conteo de repeticiones.

El **Counting Bloom Filter** extiende esta idea reemplazando cada bit por un pequeño contador, lo que permite insertar, eliminar y aproximar la frecuencia de un elemento, a costa de un mayor uso de memoria frente al Bloom Filter clásico.

El **Count-Min Sketch** es una estructura orientada a estimar la frecuencia de elementos en un flujo de datos mediante una matriz de contadores y varias funciones hash; el valor estimado corresponde al mínimo de los contadores asociados. Es especialmente adecuado para detectar direcciones IP o flujos con una tasa de paquetes anómalamente alta, como ocurre en un ataque de flooding.

El **HyperLogLog**, en cambio, no estima frecuencias sino cardinalidad: el número aproximado de elementos

---

### 4.2 Trabajos relacionados

Diversos estudios han explorado el uso de estas estructuras para la defensa frente a DDoS. Se ha propuesto un mecanismo de mitigación en el que cada nodo IoT emplea un Bloom Filter reducido para verificar comportamientos de ataque en lugar de registrar cada solicitud maliciosa de forma exhaustiva, logrando reducir el costo de memoria mientras se preserva la precisión y la latencia de detección (Liu et al., 2018). En redes definidas por software y planos de datos programables, se ha implementado monitoreo de DDoS basado en sketches (Count-Min Sketch y Bloom Filter) capaz de procesar paquetes a velocidad de línea recolectando estadísticas de tráfico de forma eficiente en memoria. Por su parte, un esquema de detección de dos niveles basado en un sketch bidireccional (Bidirectional Count Sketch) ha demostrado ser capaz de identificar víctimas de ataques de flooding sin necesidad de mantener el estado individual de cada dirección IP observada, incluso ante tasas de ataque relativamente bajas (Liu, Sun & Kim, 2011).

Estos antecedentes confirman la viabilidad de las estructuras probabilísticas para detección de DDoS, pero en su mayoría se centran en el plano de red (routers, switches programables) más que en el propio dispositivo IoT terminal, y rara vez comparan más de una estructura bajo condiciones de hardware restringido. Este proyecto busca cerrar esa brecha con una comparación empírica y controlada, enfocada en el dispositivo final.

---

## 5. Metodología propuesta

### 5.1 Dataset y generación de tráfico

Se utilizará el dataset **CICIoT2023**, desarrollado por el Canadian Institute for Cybersecurity (Neto et al., 2023), que contiene tráfico real capturado en una topología de 105 dispositivos IoT heterogéneos y 33 tipos de ataques agrupados en siete categorías (DDoS, DoS, Recon, Web-based, Brute Force, Spoofing y Mirai). De este conjunto se emplearán principalmente los subconjuntos de tráfico DDoS y DoS. De forma complementaria, se contempla la generación de tráfico propio en el entorno de pruebas para escenarios específicos de ataque.

### 5.2 Entorno de pruebas

La implementación se realizará en dos etapas: (i) un entorno simulado durante el prototipado rápido, que permitirá iterar sobre la lógica de detección y los parámetros de cada estructura sin depender de hardware físico; y (ii) un despliegue posterior en hardware real (Raspberry Pi y/o ESP32) para obtener mediciones representativas de las condiciones reales de un dispositivo IoT.

### 5.3 Esquema de conteo y ataque objetivo

El conteo se establecerá con base en la frecuencia de direcciones IP de origen y la tasa de paquetes por unidad de tiempo, alimentando cada estructura probabilística con estas variables para estimar comportamiento anómalo. El tipo de ataque específico sobre el cual se evaluará inicialmente el sistema de detección es el **SYN flood**, dada su relevancia como ataque DoS/DDoS clásico y su representación en el dataset CICIoT2023.

### 5.4 Métricas de evaluación

- Uso de memoria (bytes) por estructura, para distintos tamaños de filtro/sketch.

---

## 7. Resultados esperados

Se espera obtener una tabla comparativa que resuma el compromiso (trade-off) entre espacio en memoria, precisión de detección y velocidad de procesamiento para cada estructura evaluada, similar en estructura a la siguiente propuesta preliminar:

| Fase | Actividades principales | Duración estimada |
|------|------------------------|-------------------|
| 1. Revisión y marco teórico | Estado del arte, selección final de estructuras y dataset | 3 semanas |
| 2. Diseño experimental | Definición de parámetros (tamaño de filtros, funciones hash, umbrales de detección) | 2 semanas |
| 3. Implementación software | Codificación de Bloom Filter, Counting Bloom Filter, Count-Min Sketch (y HyperLogLog opcional) | 4 semanas |
| 4. Pruebas en entorno simulado | Validación funcional con tráfico de CICIoT2023, ajuste de falsos positivos | 3 semanas |
| 5. Despliegue en hardware real | Portado a Raspberry Pi / ESP32, medición de memoria y energía | 3 semanas |
| 6. Análisis comparativo y redacción | Consolidación de resultados, tablas comparativas, redacción final de tesis | 3 semanas |

---

## 7. Resultados esperados

Se espera obtener una tabla comparativa que resuma el compromiso (trade-off) entre espacio en memoria, precisión de detección y velocidad de procesamiento para cada estructura evaluada, similar en estructura a la siguiente propuesta preliminar:

| Estructura | Memoria | Precisión | Velocidad (ins./consulta) | Soporta borrado | Uso recomendado |
|------------|---------|-----------|---------------------------|-----------------|-----------------|
| Bloom Filter | Muy baja | Media (solo pertenencia; posibles falsos positivos) | O(1) / O(1) | No | Filtrado rápido de IPs conocidas/no vistas |
| Counting Bloom Filter | Baja-Media | Media-Alta (permite conteo aproximado) | O(1) / O(1) | Sí | Detección con expiración de entradas (ventanas de tiempo) |
| Count-Min Sketch | Baja | Alta para detectar picos de frecuencia (sobreestima) | O(1) / O(1) | No (variante Count-Min-Log sí aproxima) | Detección de flood por IP/flujo (SYN flood, UDP flood) |
| HyperLogLog (opcional) | Muy baja | Alta para cardinalidad (no frecuencia) | O(1) / O(1) | No | Detección de escaneos o ataques altamente distribuidos |

A partir de esta comparación, se espera poder formular una recomendación concreta sobre qué estructura (o combinación de estructuras) resulta más adecuada según el tipo de ataque a detectar y el perfil de recursos computacionales disponible en el dispositivo IoT. Como aporte general, el proyecto busca ofrecer una guía práctica, basada en evidencia empírica, para la selección de estructuras de datos probabilísticas en sistemas

---

## 8. References

Neto, E. C. P., Dadkhah, S., Ferreira, R., Zohourian, A., Lu, R., & Ghorbani, A. A. (2023). CICIoT2023: A real-time dataset and benchmark for large-scale attacks in IoT environment. *Sensors, 23*(13), Artículo 5941. https://doi.org/10.3390/s23135941

IoT Analytics. (2025, 28 de octubre). *State of IoT 2025: Number of connected IoT devices growing 14% to 21.1 billion globally.* https://iot-analytics.com/number-connected-iot-devices/

Liu, H., Sun, Y., & Kim, M. S. (2011). Fine-grained DDoS detection scheme based on bidirectional count sketch. In *2011 Proceedings of 20th International Conference on Computer Communications and Networks (ICCCN).* IEEE. https://doi.org/10.1109/ICCCN.2011.6006023

Liu, G., Quan, W., Cheng, N., Feng, B., Zhang, H., & Shen, X. S. (2018). BLAM: Lightweight Bloom-filter based DDoS mitigation for information-centric IoT. In *2018 IEEE Global Communications Conference (GLOBECOM).* IEEE. https://doi.org/10.1109/GLOCOM.2018.8647872
