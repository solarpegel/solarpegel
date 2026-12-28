# Contributing

Most helpful are observations from other devices and firmware versions: what the ONE did, what Solarpegel said, and
what your meter showed. Ask your assistant for `create_report`; it removes addresses, serial numbers and tokens. Read
the report before you post it.

For code:

```bash
python3 -m venv .venv && .venv/bin/pip install -e '.[test]'
.venv/bin/python -m pytest
```

- One topic per pull request, with a test.
- Say whether you tried it on a real device, and with which firmware.
- Use only registers that are published in the official integration.
- New explanations need evidence. A pattern without proof is `likely`, not `measured`.
- Sign your commits off (`git commit -s`, [DCO](https://developercertificate.org)).
- Using an assistant is fine. You answer for the result and have run it yourself.

Discussion is welcome in English and German. Many code comments are still German.

This repository is exported from our main repository. We apply accepted changes there and they come back with the next
export, with your name in the commit.
