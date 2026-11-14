"""Simulador del sistema de captura (módulo 7 del Plan ES3, Tomás).

Representa a la cámara de la planta: genera resultados de inspección y los envía a
POST /api/v1/inspecciones según el contrato docs/api_ingesta.md (K-7).

Es un sistema EXTERNO a la aplicación web: no importa nada de Django y solo se
comunica por HTTP, igual que lo haría el equipo de visión real (ES1, ES2 §2.3).

Partes (ES2, estructura de carpetas: «generador, cliente y cola local persistente»):
    generador.py   resultados de inspección sintéticos          (este paso)
    cliente.py     envío HTTP e interpretación de respuestas    (paso siguiente)
    cola.py        cola local persistente para cortes de red    (RNF-12, CP-36)
"""
