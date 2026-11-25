"""Audit RC3-02: the purpose block, appended to the 02 adaptation script prompt after the language block.

The package's 02 text names three purposes in words ("Trailer는 …, Series 일반 회차는 …, 최종 회차는 …") but the brief
only ever carried the code ``series_regular``, and nothing told the model which code means which. This block maps
``brief.purpose`` to the package's own three clauses. It adds no new behaviour to a regular episode; a missing or
unknown value reads as ``series_regular``, exactly as every earlier run was sent.

Values: ``series_regular`` (the package example's value, and every stored run's), ``series_final`` and ``trailer``.
``brief.purpose`` has no enum in the package or the backend, so these are new values, not a changed contract.
"""

RC3_PURPOSE_RULES = """## 영상 용도 규칙
- `brief.purpose`는 이번 영상의 용도다. 값에 따라 위 지시의 Trailer / Series 일반 회차 / 최종 회차 중 하나를 따른다.
  - `trailer`: Trailer. 공개 허용 범위 안에서 작품의 매력과 궁금증을 전달한다. 결말, 갈등의 해소, 정체나 반전의 답은 보여주지 않으며, 마지막 장면은 해소가 아니라 다음이 궁금해지는 질문으로 끝낸다.
  - `series_regular`: Series 일반 회차. 이번 회차 사건의 변화와 다음 질문을 전달한다.
  - `series_final`: 최종 회차. 지정된 갈등의 해소를 전달한다.
- `brief.purpose`가 없거나 위 값이 아니면 `series_regular`로 본다."""
