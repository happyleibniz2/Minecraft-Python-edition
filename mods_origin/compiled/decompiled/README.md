# Recovered sources: dependency and world-mod update

The current `mods_origin/compiled/` snapshot contains **10 top-level JARs** (3,625 class entries directly in them). Including embedded JARs, **19,718 class entries map to 14,190 primary Java files**. [index.json](index.json) contains the SHA-256, class count, and warning list per archive. There are 209 archive records; eight identical archives are represented by hash references.

Open `<JAR filename without .jar>/src/`; embedded libraries are in its `libraries/` directory. Each distinct archive has `classes.json`, `coverage.json`, and `decompiler.log`. Fabric API's aggregator JAR contains its implementations in child JARs. C2ME also puts most of its code in child modules.

* Inventory Profiles Next contains **52 case-only class-name pairs** in an embedded package. Windows cannot store both names at the same path. The second spelling is decompiled separately into `src/__case_variant__/1/`. Use `classes.json` to find the correct file for either class.
* Vineflower reported method-recovery warnings in **24 source files**: Kotlin reflection (1), Kotlin coroutines (15), Inventory Profiles Next (5), and libIPN (3). Each affected archive has `fallback/` with JDK `javap -p -c` disassembly for every flagged source's mapped classes and the alternative output CFR produced. Class coverage does not guarantee every reconstructed method is correct. Native libraries and JavaScript/resources are not Java source files.
* The earlier 18-JAR inventory was preserved in [prior-inventory/](prior-inventory/). Those JARs and old Java source trees were not present in the updated input; the earlier counts are historical.

From the repository root in PowerShell:

```powershell
python -B tools/decompile_mods.py --java 'C:\Program Files\Java\jdk-27.0.1.1\bin\java.exe' --vineflower .test_deps/decompilers/vineflower-1.12.0.jar
python -B tools/check_mod_sources.py
```

The second command independently checks each input hash, nested archive and class-to-nonempty-source mapping. Use a fresh `--output` directory when changing archives or decompiler versions. Primary reader: Vineflower 1.12.0; alternate reader: CFR 0.152. No mod JAR was launched. See the [gameplay and dependency audit](../../../mods/docs/dependency-update.md).
