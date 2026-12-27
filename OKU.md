# Yarım kalan işlerin kod yamaları (18 Ekim 2026)

Bu dal birleştirilmez; `main` ile ortak geçmişi yoktur. Bir yamayı almak için iş dalındayken:
`git show origin/claude/yarim-is-yamalari:spec-65a-kod.patch | git apply`

| Yama | Uygulandığı dal | Test dalı |
|---|---|---|
| `spec-69-kod.patch` | `claude/spec-69-yerel` (testleri de içerir) ya da `claude/project-thread-fe0oon` | `claude/project-thread-71up4b` |
| `spec-65a-kod.patch` | `claude/project-thread-8dzgzc` | `claude/project-thread-qqxkwb` |
| `spec-68c-kod.patch` | `claude/spec-45-modal-xigwto` | `claude/project-thread-p8ds2u` |

Uygulanabildikleri `git apply --check` ile denendi; testler bu yamalarla yeniden koşulmadı.
