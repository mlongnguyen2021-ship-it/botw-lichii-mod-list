# Build the custom Breath of the Wild mods

Build one Lichii overlay for **Switch 1.9.0**. It combines 4× weapon durability, ¼-cost climb jumps, swim dashes and gliding, and the True Wild Set port. The HD texture port is optional.

## What you need

- An extracted `romfs` folder from your own Switch copy of Breath of the Wild with update **1.9.0** applied.
- The original [True Wild Set ZIP](https://www.nexusmods.com/legendofzeldabreathofthewild/mods/106?tab=files). Leave this ZIP intact.
- For HD textures, download the original [HD Texture Pack](https://www.nexusmods.com/legendofzeldabreathofthewild/mods/61?tab=files) and extract it. Use the `HDTextures/RomFS` folder inside the archive.
- Python 3.12 and `oead`. The commands below use Windows PowerShell.

## Build and install

1. Download this repository and open PowerShell in its root folder. Install the Python dependency.

   ```powershell
   py -3.12 -m pip install oead==1.3.0
   ```

2. Replace the input paths and run the builder. Choose a new output folder.

   ```powershell
   py -3.12 tools/build.py --stock "D:/BOTW/romfs" --true-wild "D:/Mods/TrueWildSet.zip" --output "./BOTW Custom Mods"
   ```

   For the HD port, add `--hd "D:/Mods/HDTextures/RomFS"` to the command. The HD port also needs **8 GB of emulated memory** in Lichii’s per-game settings.

3. In Lichii, open the game’s mod directory and copy the generated `BOTW Custom Mods` folder into it. Disable the separate True Wild Set, durability, movement stamina, and HD overlays if you already have them installed. The combined overlay supplies the shared game files.

The builder reads the original archives and writes a new overlay beside its staging folder. The separate [sprint stamina patch](https://www.nexusmods.com/legendofzeldabreathofthewild/mods/129?tab=files) can stay enabled.
