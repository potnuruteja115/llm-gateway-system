# LLM Gateway with Fallback Routing

This is a standalone Python edition. All support modules for this project are included. Extract the entire ZIP before starting.

## Start on your laptop

Use Python 3.11 or 3.12. On Windows double-click `Start_Windows.bat` or run `py -3.12 start.py`. On macOS or Linux run `python3 start.py` in this folder. The first run requires internet to install dependencies. The browser opens at [localhost](http://127.0.0.1:8000). Stop with Ctrl+C.

Choose First provider down and send a message. The backup provider should answer. The built-in providers simulate model responses.

The local demo works without provider credentials. Keep this single-user project on localhost. Use only permitted documents. Any campus policies and dates are fictional. Only use public queries with an online source.

## Learn and test

See the [project notes](gateway/README.md) for the architecture and examples. From the extracted folder with the virtual environment activated, run the following.

```bash
python -m unittest discover -v
python -m gateway.benchmark
```

The evaluation writes new measurements to `results/`. On Windows you can also use `.venv\Scripts\python.exe` in place of `python`. On macOS and Linux the corresponding path is `.venv/bin/python`.
