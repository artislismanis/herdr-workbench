A finding is a claim that something in the change is wrong or missing. What a report says it checked and found right isn't one, nor is a concern that something couldn't be checked, such as field names never compared with real data, or a request for a person to check it. The same claim made twice is one finding.

A finding is **real** when the diff and the files bear it out: what it says about the code is true, and the change would be better for fixing it. A claim about code that does otherwise, about a fault that can't happen, or about one that only happens if something neither the diff nor the files show is so, isn't.

Rate every finding by what happens if it ships, whatever severity the report gives it:

- **critical**: wrong results, lost data, a hang, a crash or a security hole, on input the code really gets.
- **moderate**: a fault only in an unlikely edge case, behaviour no test covers, or a change in behaviour the work item didn't ask for.
- **low**: naming, comments, docs, or structure, with no change in behaviour.
