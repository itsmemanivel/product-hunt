1) Source		    Signals to identify
Reddit			        Repeated complaints and frustrations
GitHub Issues		    Missing functionality and developer pain points
Chrome Web Store	    Negative reviews of existing extensions
App Store		        Users requesting missing features
G2 and Capterra		    Expensive software and dissatisfied customers
Public community forums	Repetitive manual workflows
Product Hunt		    Unmet feature requests



2. Not all complaints have equal business value.
Signal	Commercial strength
"""This application is annoying"""					                Very low
"""I wish this feature existed"""					                Low
"""Is there any alternative to this software?"""			        Moderate
"""I spend three hours every day doing this manually"""			    High
"""We hired someone just to handle this process"""			        Very high
"""I'm paying $100/month but it still doesn't solve my problem"""	Very high
"""I'll happily pay for a tool that does this"""			        Very high, but unverified
Someone actively paying for an inefficient workaround			    Extremely high


3. Each opportunity should receive a score out of 100.
Evaluation criteria	Maximum score
Independent evidence of demand	            15
Frequency of the problem	                10
Severity of the problem	    	            10
Evidence of willingness to pay	            20
Gap in existing solutions	                10
Ease of reaching customers	                15
Technical feasibility for a solo developer	10
Recurring revenue potential	                5
Compatibility with your interests	        5
Total	                                   100


Suggested starting thresholds
- 80–100: Prioritise for human validation.
- 65–79: Continue collecting evidence.
- Below 65: Archive.

4. Add a dedicated rejection agent
This might be the most important component of the entire pipeline.
Instead of asking every agent to find reasons why an idea is good, create an adversarial agent whose only responsibility is to prove that the opportunity is bad.

It should investigate:
- Whether free alternatives already solve the problem.
- Whether the same complaints come from independent users.
- Whether customers have demonstrated purchasing behaviour.
- Whether a platform update could eliminate the opportunity.
- Whether the problem is frequent enough to sustain a business.
- Whether customer acquisition would be disproportionately expensive.
- Whether the proposed solution is merely a feature of an established product.
The opportunity survives only if the supporting evidence withstands this scrutiny.

5. Constraints
Constraint	            Preference
Target customers	    Individuals, professionals, creators, small businesses
Industry	            Software, IT, Tech, SAAS, Internet Business, online
Initial team	        Solo developer
MVP development time	2–14 days
Distribution	        Online, self-service
Technology	            Web, mobile, browser extensions, AI agents
Sales dependency	    Minimal enterprise sales
Infrastructure	        Low initial operating cost
Business model	        Subscription, one-time purchase or usage-based
Customer accessibility	Reachable through public communities

6. What the daily output should look like
Instead of sending 20 generic startup ideas every morning, you should send a maximum of three evidence-backed opportunity reports.

Here is a fictional example of the expected output format, not an actual researched opportunity.
Field                   Example
Problem	                Freelancers manually reconcile payments against invoices
Target customer     	Independent designers and developers
Independent complaints	34
Evidence period	        Last 90 days
Current workaround	    Spreadsheets and manual reconciliation
Time wasted	            Reported 2–4 hours weekly
Existing spending	    Some users report paying for accounting tools
Competitor gap	        Existing tools require excessive setup
Customer acquisition	Freelancer communities
MVP estimate	        7 days
Opportunity score	    84/100
Biggest risk	        Existing accounting platforms adding the feature
Next action         	Interview five freelancers


Every factual claim should have a direct source link, publication date and supporting evidence.

If no opportunities meet the threshold, you should return zero opportunities rather than inventing something to fill the report.

7. Learn my preferences
This is something I would prioritise because since i have already rejected several ideas suggested by Dot.

Every opportunity should have feedback controls such as:
- Interested
- Not interesting
- Already solved
- No commercial value
- Difficult customer acquisition
- Too much competition
- Insufficient evidence
- Too technically simple
- Too complex for a solo developer
Store these decisions and use them to improve future rankings.

8. How to discover genuinely valuable problems

Search query examples
site:reddit.com "I would pay for" "tool"

site:reddit.com "takes me hours" "manually"

site:reddit.com "looking for an alternative to"

site:reddit.com "too expensive" "software"

site:reddit.com "why is there no app"

site:reddit.com "we use spreadsheets to"

site:github.com "feature request" "workaround"

site:news.ycombinator.com "I wish there was"

site:g2.com "time consuming" "manual"

But don't rely exclusively on these phrases. Your should also discover new industries, communities, terminology and workflows through semantic search.
Extract structured evidence
For every relevant piece of content, the model should return something like this:
{
  "problem": "Manually reconciling customer invoices",
  "customer_segment": "Small business owners",
  "frequency": "Weekly",
  "reported_time_wasted_hours": 4,
  "existing_workaround": "Spreadsheets",
  "existing_spending_usd": null,
  "willingness_to_pay": "unknown",
  "severity": "high",
  "source": "reddit",
  "source_url": "...",
  "published_at": "...",
  "evidence_quote": "...",
  "confidence": 0.85
}

you must return null or unknown when information isn't available, rather than making assumptions.

Over time, i will collect thousands of these records and identify recurring problems through semantic clustering

