# Traces du workflow de référence

```text
PX-12
receive → analyze → route → retrieve → assess → generate → verify
answered · preuve PostgreSQL · réponse déterministe

PX-99 (fixture de test qui propose ensuite PX-12)
receive → analyze → route → retrieve → assess → reformulate → retrieve → assess → generate → verify
answered · 1 relance

PX-12 (fournisseur absent)
receive
unavailable · provider_unavailable

PX-12 (citation de révision altérée par le fixture)
receive → analyze → route → retrieve → assess → generate → verify
error · invalid_citations · réponse non publiée
```

Les tests comparent la sortie et les transitions significatives. Le mode de démonstration s’appuie sur la base PostgreSQL, tandis que ses décisions de langage sont déterministes.
