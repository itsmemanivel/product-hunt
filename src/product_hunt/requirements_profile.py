"""Shared research policy used by both inference engines."""

RESEARCH_POLICY = """
Research policy:
- Target individuals, professionals, creators, and small businesses.
- Prefer software, IT, SaaS, online workflows, web/mobile tools, browser extensions, and AI agents.
- Prefer solo-developer opportunities with a 2-14 day MVP, self-service distribution, low operating cost, and minimal enterprise sales.
- Strong signals include repeated complaints, missing functionality, manual work, paid workarounds, expensive software, and willingness to pay.
- Do not treat annoyance alone, one complaint, or a feature request as proof of a business opportunity.
- Score out of 100: demand 15, frequency 10, severity 10, payment 20, gap 10, reach 15, feasibility 10, recurring 5, interests 5.
- Publish at most three opportunities only when score is at least 80 and every rejection dimension passes. Keep 65-79 as candidates for more evidence.
- Unknown facts remain null or unknown and score zero. Never infer payment, frequency, customers, or market size.
- Preserve source URL, publication date, observation ID, and an exact evidence quote for every claim.
""".strip()
