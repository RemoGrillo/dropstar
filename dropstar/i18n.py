"""Tiny translation layer: strings are written in English and looked up in a catalog for the user's language.

A dict per language keeps the project free of a gettext build step; move to .po files if more languages arrive.
"""
import os


def _language():
    for var in ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG"):
        value = os.environ.get(var)
        if value and value not in ("C", "POSIX"):
            return value.split(":")[0][:2].lower()
    return "en"


IT = {
    # states
    "Off": "Spento",
    "Starting": "Avvio",
    "Loading the model…": "Caricamento del modello…",
    "Ready": "Pronto",
    "Generating": "Sta generando",
    "Reading the prompt": "Sta leggendo il prompt",
    "Stopping…": "Arresto…",
    "Error": "Errore",
    "ds4 not found": "ds4 non trovato",
    "Another ds4 is running": "Un altro ds4 è in esecuzione",
    # menu
    "Turn ds4 on": "Accendi ds4",
    "Turn ds4 off": "Spegni ds4",
    "Restart ds4 to apply the changes": "Riavvia ds4 per applicare le modifiche",
    "Model": "Modello",
    "No models found in {dir}": "Nessun modello in {dir}",
    "Open the models folder": "Apri la cartella dei modelli",
    "Context": "Contesto",
    "Above 32K the default GPU memory limit (half the RAM) is usually too small":
        "Oltre 32K il limite di memoria GPU predefinito (metà della RAM) di solito non basta",
    "Multi-token prediction (faster)": "Previsione multi-token (più veloce)",
    "Power profile": "Profilo energetico",
    "Power saver": "Risparmio",
    "Balanced": "Bilanciato",
    "Performance": "Prestazioni",
    "System resources…": "Risorse di sistema…",
    "Show the log": "Mostra il registro",
    "Copy the API address": "Copia l'indirizzo delle API",
    "Start at login": "Avvia all'accesso",
    "Quit Dropstar": "Esci da Dropstar",
    "Choose the ds4 folder…": "Scegli la cartella di ds4…",
    "Stop it (pid {pid})": "Fermalo (pid {pid})",
    # popup
    "GPU": "GPU",
    "GPU memory": "Memoria GPU",
    "CPU": "CPU",
    "RAM": "RAM",
    "Power": "Consumo",
    "swap": "swap",
    "battery": "batteria",
    "charging": "in carica",
    "on AC": "alimentato",
    "last reply": "ultima risposta",
    "no MTP": "senza MTP",
    "ds4 uses {size}": "ds4 usa {size}",
    "Apply": "Applica",
    "Copied": "Copiato",
    "Copy": "Copia",
    "Log": "Registro",
    "up {time}": "attivo da {time}",
    "{n} s": "{n} s",
    # warnings and notifications
    "{name} needs about {need} of GPU memory, more than the limit ({limit}).":
        "{name} richiede circa {need} di memoria GPU, più del limite ({limit}).",
    "{what} (pid {pid}) is using the GPU: a second model may not fit.":
        "{what} (pid {pid}) sta usando la GPU: un secondo modello potrebbe non entrarci.",
    "{model}: {over} too many in use": "{model}: {over} di troppo in uso",
    "{model} fits: {spare} to spare": "{model} ci sta: {spare} di margine",
    "Little free memory": "Poca memoria libera",
    "{name} needs about {need} of free RAM, {free} are free: close some programs or it may run out of memory.":
        "{name} richiede circa {need} di RAM libera, ne sono liberi {free}: chiudi qualche programma o la memoria "
        "potrebbe esaurirsi.",
    "Out of memory: ds4 was stopped. Close some programs or lower the context, then turn it on again.":
        "Memoria esaurita: ds4 è stato fermato. Chiudi qualche programma o abbassa il contesto, poi riaccendilo.",
    "ds4 is ready": "ds4 è pronto",
    "{model}, loaded in {seconds} s. API: {url}": "{model}, caricato in {seconds} s. API: {url}",
    "ds4 stopped with an error": "ds4 si è fermato con un errore",
    "ds4-server was not found. Choose the ds4 folder from the tray menu.":
        "ds4-server non trovato. Scegli la cartella di ds4 dal menu del tray.",
    "Could not start ds4": "Impossibile avviare ds4",
    "No model selected": "Nessun modello selezionato",
}

LANGUAGE = _language()
CATALOG = {"it": IT}.get(LANGUAGE, {})


def _(text, **kw):
    out = CATALOG.get(text, text)
    return out.format(**kw) if kw else out
