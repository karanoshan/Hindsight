# Rebuilding the PDF user guide

`docs/Hindsight-User-Guide.pdf` is built from screenshots of a demonstration collection of
fictional bookmarks, so no real account or data appears in it. Run these from the repository root
with the virtual environment active (Windows paths shown).

1. Build the demonstration collection (29 made-up bookmarks, drawn images, image text, meaning search):

   ```powershell
   python docs\guide\mockdata.py docs\guide\_demo
   ```

2. Start two demo servers in separate terminals: one with the collection and a scripted stand-in for
   the AI (it never calls a real service), and one empty, for the welcome page. The empty one needs
   `docs\guide\_empty\config.toml` with every provider set to `"none"`.

   ```powershell
   python docs\guide\demo_server.py docs\guide\_demo --port 8770 --ai
   python docs\guide\demo_server.py docs\guide\_empty --port 8771
   ```

3. Take the screenshots (written to `docs/images/`):

   ```powershell
   python docs\guide\capture.py docs\guide\_demo --base http://127.0.0.1:8770 --welcome http://127.0.0.1:8771
   ```

4. Build the PDF (needs Chrome; with `pypdf` installed, the contents list gets page numbers):

   ```powershell
   python docs\guide\build_pdf.py
   ```

The guide's text lives in `build_pdf.py`. `_demo/`, `_empty/` and `_build/` are generated and not
tracked by git.
