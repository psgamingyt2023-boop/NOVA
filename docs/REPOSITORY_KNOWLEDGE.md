# Repository knowledge in NOVA

NOVA can index selected **public GitHub repositories** and retrieve relevant
source excerpts while answering chat questions.

## Add a repository

In NOVA's Assistant chat, enter:

```text
/repo add https://github.com/owner/repository
```

Indexing runs in a background worker. NOVA indexes a bounded selection of
text/source files (up to 80 files and 4 MiB per repository), prioritising
README files and shallower source paths. Supported formats include common
Python, JavaScript/TypeScript, C/C++, C#, Java, Go, Rust, shell, JSON, YAML,
TOML, SQL, Markdown and text files.

## Manage indexed repositories

```text
/repo list
/repo remove owner/repository
/repo help
```

The index is stored in NOVA's per-user application data folder in
`repository_knowledge.sqlite3`. Removing a repository removes only NOVA's
local index; it does not delete or modify the GitHub repository.

## Security and limitations

- Only clean HTTPS URLs for public GitHub repositories are accepted.
- NOVA downloads bounded text files only; it excludes common build/vendor
  folders, binaries, environment files, credentials and secret-like filenames.
- Downloaded files are treated as untrusted reference text. NOVA never imports,
  executes, installs, or grants desktop permissions to repository code.
- Retrieved excerpts are supplied to the model with an explicit untrusted-data
  boundary. They are context, not a guarantee that an entire project has been
  understood or integrated.
- Private repositories, other Git hosting services, submodules, Git LFS
  objects, large files and full-repository cloning are not supported.
- Repository indexing requires internet access. Once indexed, retrieved
  excerpts can be used with NOVA's local Ollama model while offline.
