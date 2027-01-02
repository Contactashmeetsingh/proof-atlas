"""Run the scripted model against a private instance of the installed checker."""

from subprocess import Popen

from atlas.common.llm import Completion, FakeLLM
from atlas.formalizer import Lemma, SocketChecker, formalize_statement, prove

socket_path = "/tmp/formalizer.sock"
lemma = Lemma("node_1", "Two plus two equals four over the reals.")
answers = ["(2 : ℝ) + 2 = 4", "norm_num"]
llm = FakeLLM(
    [Completion(f"```lean\n{s}\n```", "stop", "fake", 0, 0, 0) for s in answers]
)
checker = SocketChecker(socket_path)

command = ["uvicorn", "atlas.lean_checker.app:app", "--uds", socket_path]
with Popen(command, cwd="/home/lean") as server:
    try:
        result = formalize_statement(lemma, llm=llm, checker=checker)
        assert result.status == "formalized" and result.statement == answers[0], result
        proof = prove(
            lemma,
            result.statement,
            informal_proof="Calculate.",
            dependencies=[],
            llm=llm,
            checker=checker,
        )
        assert proof.status == "proved" and proof.proof_body == answers[1], proof
        print("Scripted lemma:", result.statement, proof.status)
    finally:
        server.terminate()
