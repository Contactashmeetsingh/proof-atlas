# Contracts

A contract is the agreed input and output of one part of the system. It is
written before the code on either side, so two people can build the two sides
at the same time.

If the code and a contract disagree, the contract is right until it is changed
in its own pull request.

| Contract | Between |
|---|---|
| [lean_check.md](lean_check.md) | the Lean checker (CX-02) and everything that needs a proof checked |
| [llm.md](llm.md) | everything that calls a language model and the services that run them (CX-03) |
| [formalizer.md](formalizer.md) | the library that writes Lean from a lemma (CX-03) and Andy (CL-03) |
