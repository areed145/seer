# Add a method

A [method](../explanation/methods.md) is a calculation Seer can run. This guide adds one as a plug-in, which is how a package for one
trade, such as oil and gas, brings its own.

## 1. Write it

A method is a function of its inputs that returns the fields of a `Result`. It reads nothing and keeps nothing.

```python
from typing import Any

from pydantic import Field

from seer.methods import Example, Inputs, Method, NotEnough, Series


class LoadingIn(Inputs):
    load: Series = Field(description="The load on it, in the rating's unit")
    rating: float = Field(gt=0, description="What it is rated for")


def loading(x: LoadingIn) -> dict[str, Any]:
    pts = x.load.points()  # (time, value), in time order; a tag has been read already
    if len(pts) < 10:
        raise NotEnough(f"There are {len(pts)} readings, and it takes ten.")
    top = max(v for _, v in pts)
    return {
        "value": top / x.rating * 100, "unit": "% of rating",
        "flag": "overloaded" if top > x.rating else None,
        "says": f"Its highest load is {top / x.rating * 100:.0f}% of its rating.",
        "basis": "the highest reading over the rating",
    }


LOADING = Method(
    name="loading", title="A load against its rating", takes=LoadingIn, run=loading,
    standard="Comparison with the rating", holds="For a steady rating.", needs="Ten readings and the rating.",
    examples=(Example(
        "Ten readings of 80 on a rating of 100 are 80 %.",
        {"load": {"readings": [{"at": f"2026-01-{d:02}", "value": 80} for d in range(1, 11)]}, "rating": 100},
        {"value": 80, "flag": None},
    ),),
)
```

- Raise `NotEnough`, or `Refusal(name, why)`, when it can't answer. Never estimate instead. The sentence says what is missing.
- Describe every input: that is what the model reads to fill it in.
- Take the example's answer from the standard or by hand, not from the code.
- Raise `version` when the same inputs would give another answer.

## 2. Register it

```toml
[project.entry-points."seer.methods"]
loading = "seer_oilfield:LOADING"
```

Install the package beside Seer, name it under `methods` for the [projects](../explanation/methods.md#what-each-project-is-offered) that need it, and restart Seer. `seer method` lists it, and the model is offered it. One that can't be loaded, or
that has the name of another, is left out with a warning in the log.

## 3. Test it

```bash
seer method loading               # what it takes, and its example
seer method loading inputs.json   # run it
```

Check each example in your package's tests, as Seer's `tests/test_methods.py` does.
