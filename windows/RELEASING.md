# Publishing a Windows build

1. Review the [upstream check](https://github.com/antuzinski/dexter-windows/actions/workflows/upstream.yml). A candidate branch updates only the two dependency records in `versions.json`. Inspect the release notes, model format, extension entry points, server protocol and hashes. Update the bridge or setup code if needed.
2. Run `python scripts/test_updates.py`, install in a clean Windows folder, test a new and a reused private profile with `windows/mcp/test_browser_mcp.py`, and test the native adapter with `windows/mcp/test_batch.py`. Check the Windows model separately. Never test with a real message.
3. Choose a higher stable `vMAJOR.MINOR.PATCH` in the release field, review and merge. The workflow never publishes an untested branch.
4. From a clean checkout of the reviewed main commit, run the following in PowerShell. Use a unique tag. Do not replace an existing release asset.

```powershell
$tag = (Get-Content versions.json -Raw | ConvertFrom-Json).release
$zip = "dexter-windows-$tag.zip"
git archive --format=zip "--prefix=dexter-windows-$tag/" "-o" $zip HEAD -- LICENSE README.md README.ru.md versions.json setup.ps1 scripts windows
gh release create $tag $zip --target (git rev-parse HEAD) --title "Dexter Windows $tag" --generate-notes
gh release view $tag --json url,assets
```

Compare the asset digest to `Get-FileHash $zip`. Verify the update from an older test installation. The automatic checker accepts only the versioned ZIP attached to a stable release of this repository.
