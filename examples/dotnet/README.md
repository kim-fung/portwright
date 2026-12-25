# Example: a .NET Framework app

A small app that says which kind of process it runs in. From a Portwright checkout:

```powershell
python -m portwright check examples\dotnet
python -m portwright suggest examples\dotnet
```

The answer is one setting. To try it, build the app in Visual Studio 2022 17.11 or newer on a Windows on Arm PC with Windows 11 24H2 or newer. Before the change, the message says **X86**. After it, the message says **Arm64**.

There is also an [Electron example](../desktop).
