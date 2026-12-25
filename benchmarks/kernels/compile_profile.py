"""Where the compile time of a model's kernels goes.

    python benchmarks/kernels/compile_profile.py PROJECT MODEL

MODEL is a name `choicegraph compile PROJECT --list` prints. Each kernel of the model is compiled as
that command compiles it, but into an empty cache and under a profile, and the script prints the
Numba passes that took the time. The profiler slows Python, so read the shares, and take the
seconds from `choicegraph compile`. No data is loaded: the skims are float32 unless the project's
skim store is built and keeps them as codes.
"""

import argparse
import cProfile
import io
import os
import pstats
import re
import tempfile

PASSES = (
    r"(_runPass|ssa.py.*(reconstruct_ssa|_fix_ssa_vars)|typeinfer.py.*propagate|lowering.py.*\(lower\)"
    r"|codegen.py.*(add_ir_module|_optimize_functions|_optimize_final_module|finalize\))|interpreter.py.*\(interpret\))"
)


def main(folder: str, model: str) -> None:
    from choicegraph.core.compile_kernels import Helper, compile_all, compiled_models, find, store_coding
    from choicegraph.core.project import Project
    from choicegraph.core.settings.project_decl import ProjectDecl

    project = Project(ProjectDecl.load(folder), build=False)
    kernels, refused = find(compiled_models(project))
    wanted = [k for k in kernels if model in k.models]
    if not wanted:
        why = refused.get(model) or f"the kernels are of {', '.join(k.label for k in kernels)}"
        raise SystemExit(f"{model} has no kernel: {why}")
    coding, _ = store_coding(project)
    list(compile_all([Helper("gather")]))  # a small kernel first: the profile leaves out Numba's own start
    for kernel in wanted:
        profile = cProfile.Profile()
        profile.enable()
        (done,) = compile_all([kernel], coding=coding)  # one kernel compiles in this process
        profile.disable()
        print(f"{kernel.label}: {kernel.what}, {len(kernel.plan.legs)} skims")
        print(f"compiles in {done.seconds:.1f} s under the profiler (slower; read the shares):")
        out = io.StringIO()
        pstats.Stats(profile, stream=out).sort_stats("cumulative").print_stats(PASSES, 25)
        lines = re.sub(r"\S*/site-packages/", "", out.getvalue()).splitlines()
        first = next((i for i, line in enumerate(lines) if "ncalls" in line), 0)
        print("\n".join(line[:170] for line in lines[first:] if line.strip()))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    cli.add_argument("project")
    cli.add_argument("model")
    args = cli.parse_args()
    with tempfile.TemporaryDirectory() as cache:
        os.environ["CHOICEGRAPH_CACHE"] = cache  # read when choicegraph is imported, in main
        main(args.project, args.model)
