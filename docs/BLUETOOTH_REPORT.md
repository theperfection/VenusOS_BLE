# Rapporto tecnico Bluetooth per VenusOS_BLE

## Punto di partenza e perimetro

Il lavoro parte da `7f35006a06c502802758b76f8d6d31144294c9dd` su `fix/reliability`. La piattaforma di destinazione è Cerbo GX con Venus OS 3.85, ARMv7l, Python 3.12.15, BlueZ 5.72, GLib, D-Bus e daemontools. La sessione locale ha verificato una precedente installazione con il Blue Smart IP22 12/30, compresi GUI v2, VRM, bilancio DC, scadenza e recupero delle misure, gestione del servizio e installer. La revisione riconciliata con Dewieinns e i commit di questo rapporto hanno verifiche Cloud. Il collaudo locale delle nuove revisioni è pendente. Il checkout iniziale non conteneva un documento di passaggio delle consegne separato.

## Architetture Bluetooth

| Funzione | BlueZ D-Bus | Ricevitore HCI |
| --- | --- | --- |
| Ricezione | Eventi live `ObjectManager.InterfacesAdded` e `PropertiesChanged` per `Device1` con `ManufacturerData` sul controller selezionato. | Copie locali degli eventi LE Meta dal canale `HCI_CHANNEL_RAW`. Il parser distingue report legacy ed extended. |
| Gestione scansione | Una sessione e un filtro per mittente D-Bus. BlueZ coordina e combina le richieste dei client che usano la sua API. | Un altro servizio gestisce scansione e parametri radio. Il gateway legge gli eventi che arrivano al controller selezionato. |
| Duplicati | `DuplicateData=true` chiede a BlueZ di notificare anche dati advertising identici. Altri livelli dello stack possono ridurre gli eventi osservabili. | Il flusso dipende dalla politica del controller e da chi gestisce la scansione. Gli annunci validi ricevuti, anche uguali, aggiornano la freschezza. |
| GATT | I client BMS possono aprire connessioni tramite BlueZ o il proprio stack. Scansione, connessioni e scheduling radio condividono il controller. | Il gateway non apre connessioni. Se la scansione viene temporaneamente sospesa da un'altra operazione, il ricevitore riprende con i primi nuovi eventi. |
| Validità | Il bridge Venus usa il tempo monotono dall'ultima decodifica valida. | Lo stesso bridge gestisce la disponibilità e la scadenza. Il silenzio del controller è una diagnostica separata. |

`Discovering` è lo stato della discovery gestita da BlueZ. Una scansione gestita tramite comandi HCI esterni può essere invisibile a quella proprietà. Una pausa della discovery durante GATT può dipendere da scheduling, firmware, capacità del controller o policy del kernel. Un socket raw in lettura condivide la consegna degli eventi, senza acquisire la gestione del controller. Il kernel può limitare la maschera `HCI_FILTER` con cui un processo non privilegiato si iscrive a LE Meta. Il gateway controlla la maschera effettiva. [API Adapter di BlueZ 5.72](https://github.com/bluez/bluez/blob/5.72/doc/org.bluez.Adapter.rst) · [Gestione della discovery in BlueZ 5.72](https://github.com/bluez/bluez/blob/5.72/src/adapter.c) · [Socket HCI Linux](https://github.com/torvalds/linux/blob/v6.6/net/bluetooth/hci_sock.c)

### Scansione nativa Victron e convivenza

La revisione pubblica di `dbus-ble-sensors` esaminata è `b2d17e7` (v0.37). Usa socket HCI, gestisce l'elenco dei controller e configura scansione LE passiva con finestra di 15 unità da 0,625 ms. L'intervallo vale 90 unità, oppure 15 con `ContinuousScan`. Prova l'indirizzo locale random e ripiega su quello pubblico. Abilita la scansione senza filtro duplicati e la riabilita periodicamente ogni dieci secondi. Il comportamento effettivo della versione 3.85 sul Cerbo deve essere verificato dalla sessione locale. Il sorgente pubblico consultato non identifica da solo il binario installato. [Sorgente Victron `ble-scan.c`](https://github.com/victronenergy/dbus-ble-sensors/blob/b2d17e762f9ebdd246f1328260b0acc950ca49c0/src/ble-scan.c)

L'issue Victron #12 descrive collisioni in cui i comandi HCI raw del servizio nativo e la discovery D-Bus osservano stati diversi. La PR #13, aperta al momento dell'analisi, riguarda controller Bluetooth 5 che rifiutano procedure extended quando è già stata configurata una scansione legacy. Il supporto ai report extended del ricevitore non risolve quella collisione. La compatibilità con il BMS va verificata con gli adattatori e i driver effettivi, in particolare durante riconnessioni GATT. [dbus-ble-sensors #12](https://github.com/victronenergy/dbus-ble-sensors/issues/12) · [dbus-ble-sensors #13](https://github.com/victronenergy/dbus-ble-sensors/pull/13) · [Venus #1597](https://github.com/victronenergy/venus/issues/1597)

### Riferimento MiSaren e licenze

MiSaren `63c0cec` usa libc con `ctypes` per gestire le build Python senza `AF_BLUETOOTH` in `socket`. Filtra LE Meta, legge i due formati di advertising, usa watch GLib e rileva gli adattatori da sysfs. Il listener apre più controller, gestisce la rimozione o l'errore del socket ed è testato con socket pair e frame sintetici. Il watchdog può inviare il comando globale di abilitazione scansione dopo silenzio prolungato. Il codice per connessioni GATT e VE.Smart può inoltre modificare i parametri di scansione per il controllo dei dispositivi. Qui il ricevitore sceglie un solo controller, verifica il filtro effettivo e gestisce lunghezze, report multipli e frammenti. Il timer rileva silenzio e disponibilità del socket. [Listener MiSaren](https://github.com/MiSaren/venus-os-victron-ble/blob/63c0cec1b927f2e3dc7f9e7cbb16e541de17ffb4/victronble/hci.py) · [Architettura e test MiSaren](https://github.com/MiSaren/venus-os-victron-ble/blob/63c0cec1b927f2e3dc7f9e7cbb16e541de17ffb4/docs/design.md)

Il repository e MiSaren sono MIT. Il parser già vendorizzato è attribuito a `keshavdv/victron-ble`, che pubblica sotto Unlicense. `velib_python` è MIT e usato tramite la dipendenza Venus esistente. Il materiale consultato di `dbus-ble-sensors` non contiene un file di licenza alla radice né una dichiarazione nel sorgente di scansione esaminato. Il backend è un'implementazione nel repository basata sul protocollo e sull'ABI Linux. Le fonti di MiSaren, BlueZ, Linux e Victron sono riferimenti tecnici. [Licenza MiSaren](https://github.com/MiSaren/venus-os-victron-ble/blob/63c0cec1b927f2e3dc7f9e7cbb16e541de17ffb4/LICENSE) · [Licenza del parser](https://github.com/keshavdv/victron-ble/blob/main/LICENSE) · [Licenza velib_python](https://github.com/victronenergy/velib_python/blob/master/LICENSE)

### Quando manca la scansione

| Strategia | Valutazione |
| --- | --- |
| Riutilizzo esclusivo della scansione esterna | Implementata. Minimizza l'impatto su BlueZ, sensori nativi e BMS. Richiede scansione sullo stesso controller. |
| Attesa e ripresa automatica | Implementata. Il gateway monitora adattatore e silenzio, lascia scadere la telemetria e si riprende quando riceve annunci validi. Gli annunci di altri produttori possono indicare attività radio, mentre `/Connected` dipende dal dispositivo configurato. |
| Fallback automatico BlueZ opzionale | Valutato e rinviato. Una sessione BlueZ può attivare la scansione quando è assente, ma il silenzio da solo non distingue scansione spenta, radio senza trasmettitori, filtro duplicati o pausa durante GATT. La scelta esplicita `backend = "bluez"` è disponibile. |
| Fallback tramite comandi HCI diretti | Valutato e rinviato. Può cambiare lo stato globale della radio e interferire con scanner nativi e connessioni GATT. Il ricevitore di questa revisione non invia comandi al controller. |

## Correzioni e differenze rispetto agli upstream

- **Discovery BlueZ.** La baseline chiamava `SetDiscoveryFilter` e `StartDiscovery` in modo sincrono e proseguiva dopo il primo errore. Ora le richieste sono asincrone e i ritentativi GLib seguono intervalli di 1, 2, 4, 8, 16, 32 e fino a 60 secondi. Gli eventi live vengono ascoltati anche se la discovery non è ancora riuscita. Un filtro transitoriamente indisponibile può essere ripristinato dopo l'avvio della discovery. Cambi di proprietario BlueZ o di disponibilità dell'adattatore invalidano le risposte ai tentativi precedenti. `InProgress` viene gestito ritentando dopo il rilascio, se possibile, della sessione del solo mittente privato. SIGTERM e SIGINT annullano i retry. Chiudere la connessione privata rilascia la discovery di quel mittente anche durante una richiesta.
- **Freschezza e mapping Venus.** Le misure omesse in un annuncio valido vengono invalidate anche sui mapping batteria, SmartSolar e Orion XS. La potenza derivata scade quando manca uno dei suoi operandi. Lo stato numerico zero è conservato anche quando la lettura offre un valore di ripiego. La scadenza per assenza di annunci continua a invalidare ogni misura dinamica. Gli aggiornamenti RSSI senza dati produttore non rinnovano la validità.
- **Percorso Linux senza Venus.** La baseline importava `BaseScanner`, assente dal parser vendorizzato. Il percorso BlueZ tramite Bleak usa ora l'API pubblica di Bleak e lo stesso decoder dei percorsi Venus. MQTT e InfluxDB ricevono la stessa struttura delle letture attraverso il bridge già esistente.
- **Ricevitore HCI.** Un parser separa framing HCI e Manufacturer Specific Data. Il gateway accetta solo dati Victron Instant Readout di indirizzi configurati. I due backend riusano configurazione, parser, decodifica AES-128-CTR, output e timeout. Il ricevitore integra socket e timer nel ciclo GLib, usa una quota di letture per dispatch e riapre un socket perso. Un report troncato o un messaggio con lunghezza o numero di report incoerenti viene scartato.
- **Ereditarietà Git.** Dewieinns `3d26f1b` integra già correzioni per hook di avvio, stato numerico, numero di uscite, pubblicazione iniziale D-Bus, scadenza e arresto. La baseline del fork aggiunge gestione del boot hook, scadenza completa AC charger, sessione BlueZ privata e audit. Il presente lavoro estende questi comportamenti. Il mapping AC preserva un solo servizio `com.victronenergy.charger` e calcola la potenza DC per uscita. Il sorgente pubblico di SystemCalc somma tensione per corrente dall’uscita 0 di ciascun servizio charger. La PR originale #2 proponeva anche un servizio `dcsource` sugli stessi dati. Quel mapping parallelo non fa parte di questi branch. [Dewieinns](https://github.com/Dewieinns/VenusOS_BLE/tree/3d26f1b932153ea34d7cf994afa5a9b16f8cf9f6) · [mk4001 #2](https://github.com/mk4001/VenusOS_BLE/pull/2) · [mk4001 #3](https://github.com/mk4001/VenusOS_BLE/issues/3) · [mk4001 #11](https://github.com/mk4001/VenusOS_BLE/issues/11) · [Aggregazione charger in SystemCalc](https://github.com/victronenergy/dbus-systemcalc-py/blob/11c6f8d07f835cc773c3cd7d4c25ac3fe2aec033/dbus_systemcalc.py#L691-L711)

## Verifica automatica

Copertura di istruzioni e diramazioni sul pacchetto `src`. I risultati nella tabella misurano pytest. L'integrazione separata avvia processi figli su un bus D-Bus isolato ed è riportata a parte.

| Verifica | Baseline `7f35006` | Affidabilità `bfc3efd` | HCI `3683956` |
| --- | --- | --- | --- |
| Test passati | 16 | 25 | 39, compresi due test con Bleak 1.1.1 installato fuori dal checkout |
| Copertura complessiva | 50% | 54% | 69% |
| `bluez_scanner.py` | 49% | 76% | 79% |
| `venus_dbus.py` | 79% | 88% | 88% |
| `hci.py` / `hci_scanner.py` / `advertisements.py` | — | — | 94% / 83% / 95% |
| Sintassi Python e degli script shell | OK | OK | OK |
| ShellCheck 0.10.0 | OK | OK | OK |
| Ruff 0.13.2 | Un import inutilizzato in `influxdb.py` | OK | OK |
| Integrazione D-Bus isolata | Fixture Cloud iniziale, ricezione e timeout con discovery simulata | Fixture del repository in modalità BlueZ, con ripristino dopo errore filtro e `NotReady` | Fixture del repository, BlueZ e HCI |

Il Cloud usa Python 3.12.14. La fixture di integrazione usa `velib_python` reale e un caricabatterie sintetico AES-CTR. Verifica il rilascio della sola sessione BlueZ del gateway, il valore numerico di stato, un solo servizio charger, potenza DC di 32 W durante annunci ripetuti, scadenza, recupero con gli stessi byte e arresto pulito. Nel percorso HCI gli eventi H4 legacy ed extended attraversano il watch GLib da un socket pair, che sostituisce il socket kernel. I test unitari simulano anche sparizione e ritorno del controller, filtro HCI insufficiente, pacchetti malformati, report multipli e arresto durante il retry. I test dell'installer e quelli dell'audit sono inclusi nella suite.

Esecuzione dell'integrazione dalla radice, con Python provvisto di `dbus-python`, PyGObject e `cryptography` e con il percorso di un checkout pubblico di `velib_python`:

```sh
PYTHONPATH=src dbus-run-session -- python3 -B tests/integration_bluetooth.py "$VELIB_PATH"
```

L'opzione `--bluez-only` esegue solo BlueZ. La fixture Cloud originaria girava sulla baseline ma assumeva un solo tentativo di discovery e un `StopDiscovery` esplicito sul mock. La fixture del repository verifica i nuovi contratti e consente di provare separatamente ciascun branch senza modificare l'ambiente predisposto.

### Audit di pubblicazione

L'audit integrale ha superato Gitleaks 8.30.1, controllato la raggiungibilità e ispezionato il checkout di un clone completo, con le ref `refs/heads/fix/reliability` e `refs/heads/feature/hci-backend`. Sul commit funzionale HCI ha verificato 294 oggetti Git, 411 contenuti e 119 percorsi. Sono state usate la policy e le eccezioni preesistenti. Prima di pubblicare, ripetere l'audit sulle punte esatte candidate dopo ogni modifica e completare l'audit privato locale. Il risultato dell'audit pubblico non autorizza la pubblicazione. Nessuna operazione è stata eseguita sul Cerbo.

## Configurazione e rollback

BlueZ è il default per i file già esistenti. Per selezionare la ricezione passiva, vedere la [procedura Venus OS](VENUS_OS.md#passive-hci-reception).

```toml
[bluetooth]
backend = "hci"
adapter = "auto"
```

`auto` segue un solo controller per volta a partire dall'indice più basso apribile. Con più controller, specificare quello usato dalla scansione esterna, ad esempio `adapter = "hci0"`. L'apertura di un socket non dimostra che il controller stia già scansionando. Su Linux il processo deve poter ricevere LE Meta mediante raw socket, normalmente con `CAP_NET_RAW`.

Per ripristinare BlueZ, fermare il gateway con `svc -d /service/victron-ble-dbus`, impostare `backend = "bluez"` o rimuovere la sezione e riavviare con `svc -u /service/victron-ble-dbus`. Se il rollback richiede il codice precedente, sostituirlo a servizio fermo usando la revisione verificata localmente. Al riavvio controllare `/Connected` e valori aggiornati.

## Limiti e collaudo hardware per Codex locale

I report extended completi sono supportati. Il gateway scarta le sequenze frammentate osservate e non ricompone i segmenti. Con un controller che filtra duplicati, la disponibilità riflette gli annunci effettivamente consegnati. Il formato Instant Readout usa AES-CTR con un byte di controllo della chiave, secondo il parser esistente. Il test Cloud non esercita l'ABI sul kernel del Cerbo, le autorizzazioni del supervisore, i parametri radio, la concorrenza GATT, l'aggregazione SystemCalc o VRM.

1. Annotare la revisione installata già validata, gli SHA delle revisioni candidate, firmware, kernel, BlueZ, Python e controller, mantenendo identificativi e configurazione operativa nella sessione locale. Preparare il rollback prima dell'installazione.
2. Collaudare `fix/reliability` con la configurazione esistente. Verificare avvio normale, ripresa dopo indisponibilità transitoria, stop con `svc -d`, riavvio con `svc -t` e ripartenza dopo reboot. Provare l'indisponibilità del controller in una finestra autorizzata o su un adattatore di prova, senza interrompere i BMS in esercizio.
3. Collaudare HCI con `dbus-ble-sensors` attivo. Verificare indice e autorizzazioni, ricezione con l'IP22 12/30 e funzionamento dei sensori nativi. Con più adattatori verificare selezione esplicita, rimozione e ritorno di un dongle di prova. Se disponibile, verificare entrambe le famiglie di report su controller adatti.
4. Su un controller o in una finestra di prova, osservare assenza di scansione, scadenza dei valori e ritorno automatico della telemetria riattivando lo scanner esterno. Osservare separatamente perdita del solo IP22 e annunci identici per più di un intervallo di timeout.
5. Con lo stesso controller verificare i BMS con monitoraggio attivo e nelle fasi di connessione e riconnessione GATT. Confrontare errori e continuità con una sessione di riferimento. Controllare che fermare il gateway HCI non interrompa i sensori nativi o i BMS e che nessun comando controller provenga dal gateway.
6. Confrontare D-Bus, GUI v2, SystemCalc e VRM durante carica, riposo, assenza di annunci e recupero. Verificare una sola sorgente per l'IP22, il contributo DC atteso e i tipi numerici, compresi zero, valori invalidi e potenza calcolata per uscita.
7. Provare il ritorno a BlueZ. Registrare l'esito per ciascuna revisione, aggiornando il riferimento stabile solo dopo esito hardware positivo e autorizzazione locale.

## Commit e revisione

| Branch | Commit prodotti |
| --- | --- |
| `fix/reliability` | `9d60f7ea9859fbb9a2ebbf697324b8bd740b0ae8` — retry BlueZ e misure indisponibili. `bfc3efd66538d8005a88049ae1cb70f799168c77` — recupero del filtro anche dopo l'avvio. |
| `feature/hci-backend` | `3683956cd4ee3f3dd0c8b9645d0f8e7068b28565` — backend HCI, decoder condiviso, compatibilità Linux, test e guide. Il commit successivo contiene questo rapporto. |

La prima PR può usare `main` del fork come base e `fix/reliability` come head. La descrizione deve distinguere il delta riconciliato già presente in `7f35006` dalle due correzioni aggiunte. Titolo proposto **Recover BlueZ discovery and expire unavailable Venus readings**. Allegare la riproduzione di `NotReady`, i test di scadenza e l'esito isolato D-Bus. Se serve esaminare solo i nuovi commit, l'intervallo locale `7f35006..fix/reliability` isola il delta.

La seconda PR può usare `fix/reliability` come base e `feature/hci-backend` come head. Titolo proposto **Add optional passive HCI advertising reception**. Allegare fixture legacy ed extended, comportamento senza scansione, procedura di rollback e stato del collaudo. Dopo l'integrazione della prima PR con cronologia preservata, la seconda può essere indirizzata a `main` verificando di nuovo il diff. In caso di squash, preparare un nuovo branch di revisione con i soli commit HCI sulla nuova base, senza force push. Qualsiasi pubblicazione o apertura di PR richiede approvazione.
