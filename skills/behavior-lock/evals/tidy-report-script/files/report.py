import csv, sys

rows = []
f = open(sys.argv[1], encoding="utf-8")
r = csv.reader(f)
i = 0
for x in r:
    if i != 0:
        rows.append(x)
    i = i + 1
names = []
totals = []
for x in rows:
    n = x[0].strip()
    a = x[1]
    if a == "":
        a = "0"
    if n in names:
        k = names.index(n)
        totals[k] = totals[k] + float(a)
    else:
        names.append(n)
        totals.append(float(a))
done = []
while len(done) < len(names):
    best = -1
    for k in range(len(names)):
        if k in done:
            continue
        if best == -1 or totals[k] >= totals[best]:
            best = k
    done.append(best)
    print(names[best] + "," + str(round(totals[best], 1)))
print("rows," + str(len(rows)))
