/*
 * HoLiTherm: Einstellungen für den Thread-Router (OpenThread Border Router), beim Übersetzen eingesetzt mit
 * -DOT_PROJECT_CONFIG (siehe bauen.sh). Am Quelltext selbst wird nichts geändert.
 */
#ifndef OPENTHREAD_HOLITHERM_CONFIG_H_
#define OPENTHREAD_HOLITHERM_CONFIG_H_

/* Das Programm läuft unter eigenem Benutzer, nicht als root: Befehls-Anschluss und Sperrdatei liegen in seinem Ordner. */
#define OPENTHREAD_POSIX_CONFIG_DAEMON_SOCKET_BASENAME "/run/holitherm-thread/%s"

/* Unter diesem Namen finden Apps und Matter-Programme den Router im Heimnetz (_meshcop._udp). */
#define OPENTHREAD_CONFIG_BORDER_AGENT_MESHCOP_SERVICE_BASE_NAME "HoLiTherm Thread-Router "

/* Der Weg über das eigene Funknetz geht vor Wegen, die der NetworkManager aus dem Heimnetz lernt. */
#define OPENTHREAD_POSIX_CONFIG_NETIF_PREFIX_ROUTE_METRIC 64

/* Mehr Platz für zerteilte Nachrichten, die gerade weitergereicht werden (Vorgabe: 16). */
#define OPENTHREAD_CONFIG_DELAY_AWARE_QUEUE_MANAGEMENT_FRAG_TAG_ENTRY_LIST_SIZE 64

#endif
