Coded by Okan Tiktas

DOMAIN FINDER 3.0 — DESKTOP EDITION

WINDOWS SETUP
1. Extract the ZIP into the folder where you keep your old Domain Finder.
   Do not delete domain_history.sqlite3 or the previous domain_results folder.
2. Double-click Start_Domain_Finder.bat. Alternatively, in PowerShell:
   python DomainFinder.py
3. Python 3.9+ with Tkinter is required. No pip packages needed.

FIRST SEARCH
Choose Media or Mixed, 1000 candidates, lengths 6–12, delay 1.5 seconds.
Select Preview only to generate names without any RDAP requests.
Uncheck Preview only and click Start search to perform live checks.
In Custom mode, enter comma-separated keywords. Other modes ignore keywords.
Use Advanced to customize retry timing and random seed.
Use Files to import a text list, choose a database or output folder, or skip old names.
If you use a different folder from your old script, choose the old database in Files.

RESULTS
The table defaults to Unregistered. Change Show to view All, Registered or Unknown.
Click a column heading to sort. Find filters by domain text.
Copy unregistered copies all registry-not-found results to the clipboard.
Export visible writes the currently filtered rows as TXT or CSV.
Each live run creates a timestamped folder with candidates.txt, available.txt,
registered.txt, unknown.txt, pending.txt and results.csv. Results are saved during the run.
Stop cancels between requests and during retry waits; an active network request may
need to finish first. Use Files > Load unknown / pending list to resume manually.
If the registry restricts access or returns three consecutive unknown results, the
search stops to avoid unnecessary traffic. Retry later.
Save preferences stores settings beside the script in domain_finder_settings.json.
The old CLI is available: python DomainFinder.py --cli --help

IMPORTANT
Unregistered = RDAP 404 from the authoritative registry with an empty or valid error
body. It is not a guarantee of purchase availability, price, or trademark clearance.
Confirm registration and renewal prices at your registrar. Naming scores are basic
heuristics, not market research. Domain status can change; use Recheck when needed.

TESTING
Offline Linux/Tk GUI tests and simulated search results passed. Native Windows
execution and live registry integration have not been tested in this environment.
