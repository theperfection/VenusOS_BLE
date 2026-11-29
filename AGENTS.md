# Istruzioni per VenusOS BLE

## Sicurezza e pubblicazione

- Gestire chiavi AES, credenziali SSH, password, token e PIN soltanto nella sessione locale autorizzata. Tenerli fuori dal repository, dagli argomenti dei processi, da Codex Cloud e dai GitHub Secrets.
- Escludere indirizzi, numeri di serie, hostname e percorsi personali, configurazioni operative, log, catture radio, report privati e archivi dal checkout di pubblicazione. Controllare anche nomi file, messaggi, autore e committer, tag annotati, file ignorati e non tracciati. Rimuovere il materiale locale dal checkout prima dell'audit.
- Usare solo fixture sintetiche e riproducibili o fonti pubbliche con licenza verificata e attribuzione. Evitare segreti anche dentro dati codificati. Non inserire valori locali nelle regole, nei test e nella CI.
- Eseguire l'audit pubblico con Gitleaks e un clone completo, indicando le ref esatte. La sessione locale esegue anche l'audit privato e i propri hook. Un controllo impossibile, incompleto o fallito blocca la pubblicazione. Non ignorare le segnalazioni o riscrivere la cronologia per aggirare il blocco.

## Sviluppo e contribuzione

- Conservare la licenza MIT, gli autori e i riferimenti upstream. Separare correzioni, test e modifiche di sicurezza in commit coerenti.
- Mantenere il gateway in sola lettura per l'hardware e limitare le modifiche alla richiesta. Verificare tipi D-Bus, validità delle misure e assenza di doppia contabilizzazione quando si cambia il mapping.
- Verificare i test automatici in Cloud o in un ambiente locale isolato. Riservare SSH, installazione, credenziali, radio BLE e verifiche su GUI e VRM alla sessione locale autorizzata. Registrare quale commit ha superato ciascun tipo di collaudo.
- Proporre PR con il problema riprodotto, i test effettuati e le eventuali verifiche hardware pendenti. Richiedere autorizzazione per pubblicare o modificare un'installazione operativa.
