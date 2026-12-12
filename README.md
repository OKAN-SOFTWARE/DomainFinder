# Domain Finder

A Windows desktop tool for generating brand-name ideas and checking whether their `.com` domains have registration records. Built with Python and Tkinter, without third-party Python packages.

I built Domain Finder to spend less time checking domain names one by one and more time evaluating the names that could actually work for a project.

## Features

- Eleven generation modes, including media, abstract, tech, cyber, invented names and custom keywords.
- Adjustable name length, exclusions, candidate count and request delay.
- Direct lookups using Verisign's `.com` RDAP endpoint, with paced requests and retries.
- Live progress, sortable results, search filters and copy/export controls.
- SQLite search history to avoid repeating completed lookups, with an option to recheck.
- Timestamped TXT and CSV exports, including unknown and unfinished candidates.
- Preview mode for offline name generation and a command-line interface for scripting.

## Getting started

Install Python 3.9 or newer with Tcl/Tk support. On Windows, download or clone this repository, then double-click `Start_Domain_Finder.bat`. Alternatively:

```powershell
python DomainFinder.py
```

In the application, choose a generation mode, set the candidate count and name length, and click **Start search**. Start with Media or Mixed, 1,000 candidates, 6–12 characters and a 1.5-second request delay. Select **Preview only** to generate names without sending any network requests.

### Command-line usage

```powershell
python DomainFinder.py --cli --help
python DomainFinder.py --cli --mode media --count 50 --dry-run
python DomainFinder.py --cli --mode mixed --count 1000 --min-length 6 --max-length 12 --delay 1.5
python DomainFinder.py --cli --mode file --infile my_names.txt --recheck --delay 2
```

### Search results

Each live search creates a timestamped folder in `domain_results/` containing `candidates.txt`, `available.txt`, `registered.txt`, `unknown.txt`, `pending.txt` and `results.csv`. The default history database and preferences are stored locally beside the application when using the GUI. You can select a different history or output location in the Files tab. Keep these files private if they contain your planned brand names or local paths.

**Unregistered** means the authoritative registry returned a qualifying RDAP 404 response. This does not guarantee that a name can be purchased, that it costs standard registration pricing, or that it is free of trademark conflicts. Unknown results are not availability confirmations. Verify your shortlisted names with a registrar and a trademark search. Naming scores are simple heuristics, not brand appraisals. Use reasonable request rates and respect registry restrictions.

## Development

Run offline tests without contacting the registry:

```powershell
python -m unittest discover -s tests -v
```

The source can run on systems with Python and Tkinter; the included launcher targets Windows. Live registry responses may vary. See `README_DomainFinder.txt` for detailed desktop instructions.

## License

MIT — Copyright (c) 2026 Okan Tiktas.

Coded by [Okan Tiktas](https://github.com/OKAN-SOFTWARE).
