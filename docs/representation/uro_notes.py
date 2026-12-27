"""Interpretation of the twenty bounded URO comparisons in the offline edition."""

# Question, A, B, bounded answer, mechanism, next test, raw case key, related pilot.
NOTES = {
    "URO-01": (
        "When do bytes behave like audio samples?", "Single bytes", "16-bit samples",
        "On the quadratic curve, pairing bytes cut the frame from 520 to 26 bytes. The byte ramp grew from 23 to 28 bytes.",
        "The curve was written as little-endian words. Taking second differences across whole words exposes a constant step in the slope. Treating the low and high bytes as separate samples hides that pattern. Both methods stored noise and shuffled bytes directly.",
        "Shift the pairing by one byte, reverse the byte order and charge for preserving any unmatched tail.",
        "ramp", "URO-101"),
    "URO-03": (
        "Which neighbour predicts a pixel?", "Previous byte", "One row above",
        "Looking one row up saved one byte on the column pattern but cost 27 on the row pattern. Flat and noisy inputs tied.",
        "Each row spans 32 bytes. The vertical predictor aligns repeated columns but must start with a whole row of initial values. On the horizontal ramps, adjacent bytes already differ by one almost everywhere.",
        "Vary the width and price a switch between horizontal and vertical prediction for each row.",
        "rows", "URO-41"),
    "URO-04": (
        "Can a second frame be a move and a correction?", "No movement", "Circular shift",
        "The shifted pair fell from 520 to 290 bytes. Changing one byte after a different shift still saved 227 bytes.",
        "Both frames belong to the packet. The moving predictor tries 16 circular displacements, chooses the most exact matches and includes a shift byte before compression. Static frames tied at 289 bytes. Unrelated frames used raw storage.",
        "Expose new pixels at the edges instead of wrapping them around. Charge the new pixels and compare against a fresh keyframe.",
        "noise", "URO-05"),
    "URO-05": (
        "Can one wave describe seven more?", "Fixed phase", "Choose each phase",
        "The shifted cycles shrank from 520 to 108 bytes. Four edits raised that result to 118 bytes. Already aligned cycles tied.",
        "The first 64 samples form a template. Each later cycle tries all 64 starting positions and stores its chosen position and exact corrections. A shared period is built into this experiment. Finding an unknown period would add work.",
        "Allow gradual period drift and include the cost of finding and signalling the cycle length.",
        "aligned", "URO-04"),
    "URO-13": (
        "How long a burst can the same parity survive?", "Adjacent groups", "Interleaved groups",
        "Interleaving reduced failed recoveries from 236 to 47 across 275 known bursts. Every burst through eight bytes was recoverable. Every longer burst tested failed.",
        "Each of eight groups has three data bytes and one parity byte. A group can recover one identified erasure. Interleaving visits every group before revisiting the first, so a ninth consecutive loss must hit one group twice.",
        "Keep the 32-byte budget and test separated bursts, missing layout metadata and errors whose positions are unknown.",
        "9", "URO-20"),
    "URO-20": (
        "Do two encodings make two independent backups?", "Two delta copies", "Delta and XOR",
        "Using two decoders reduced failed reads from 10 to 9 across 15 fault sets. Both layouts failed whenever the shared reader disappeared.",
        "The copies occupy 272 bytes in either layout. A second decoder survives loss of the first, yet it can fail at the same time as the only copy the first decoder can read. The experiment weights all fault sets equally and assumes both decoders are installed.",
        "Price independent reader software and compare shared and separate failure paths under a declared fault distribution.",
        "reader", "URO-13"),
    "URO-26": (
        "What does rotating a shape save?", "Exact tiles", "Shapes and orientations",
        "Four shapes seen in eight orientations each took 61 bytes instead of 285. Exact repeats and unrelated shapes each cost 12 bytes more.",
        "A dictionary entry can stand for every rotation and reflection of an 8 × 8 tile. Restoring its orientation costs three bits per tile, or 12 bytes for 32 tiles. Those bits only pay when enough dictionary entries disappear.",
        "Add symmetric and one-pixel variants. Include the 264-byte raw frame as a third choice.",
        "repeats", "URO-27"),
    "URO-27": (
        "When does a boundary cost more than the shape?", "Packed cells", "Row boundaries",
        "Boundaries won on the solid, wedge and ring. The alternating grid alone grew from 72 to 528 bytes, reversing the combined result.",
        "The bitmap uses 64 payload bytes. Boundary coding spends 16 bytes on row counts and one byte each time a row switches between empty and full. With equal framing, 48 switches tie the bitmap and more switches lose.",
        "Keep area fixed and vary perimeter. Compare a single layout with a paid choice for each row.",
        "alternating", "URO-82"),
    "URO-41": (
        "Can folding reveal a hidden repeat?", "Previous byte", "Choose a row width",
        "A 16-byte repeat fell from 520 to 25 bytes. A 17-byte repeat stayed at 520. The first case supplied all 495 bytes of savings.",
        "The search tries powers of two up to 256. At width 16 the first row supplies every later value, leaving just 16 seed bytes, one width byte and eight framing bytes. No tested width aligns the period of 17.",
        "Add non-power-of-two widths. Compare search cost and encoded size with an explicit repeat-length predictor.",
        "period17", "URO-03"),
    "URO-61": (
        "When should a block boundary move?", "Fixed quarters", "Choose three cuts",
        "Moving the cuts saved 37 bytes on the displaced step and 93 on the scattered ranges. Already aligned data and noise each cost three extra bytes.",
        "Every segment stores its minimum and the bit width of its offsets. Searching 455 ways to place three cuts on a 16-byte grid can isolate narrow ranges. Sending the three cut positions costs three bytes even when fixed quarters work.",
        "Add a fixed-layout escape and compare a cheap change detector with all 455 choices. Measure search time separately.",
        "aligned", "URO-41"),
    "URO-67": (
        "Does undoing a moving sum save space?", "Observed bytes", "Invert an eight-term sum",
        "The matching filter saved 70 bytes. A seven-term input cost 113 more and noise cost 205 more. The four frames grew by 251 bytes overall.",
        "Subtracting consecutive observations removes the seven shared terms of an eight-term sum. Adding back the recovered value eight places earlier yields the next coefficient. With a mismatched filter the coefficients can leave the byte range and require two bytes each.",
        "Compare a paid choice of filter lengths with direct storage and first differences. Vary the initial boundary samples.",
        "mismatch", "URO-101"),
    "URO-82": (
        "When is it cheaper to list the holes?", "Bitmap or set positions", "Also allow missing positions",
        "The 31 densest masks saved 496 bytes together. The other 226 masks tied, including all 195 in the middle range.",
        "A 256-bit bitmap takes 32 bytes before framing. A list takes one count byte plus one byte per exception. With 30 holes or fewer the negative list wins. At 31 holes the bitmap ties it.",
        "Compare clustered and scattered holes at identical weights against run lengths and ranked subsets.",
        "middle", "URO-89"),
    "URO-89": (
        "Should a graph list its missing edges?", "Present edges", "Missing edges",
        "Listing gaps shrank the complete graph from 129 to 9 bytes. The path grew from 24 to 114 bytes. Both layouts restored every vertex degree.",
        "Sixteen labelled vertices admit 120 undirected pairs without loops. At one byte per listed pair the two lists tie at 60 edges. A packed bitmap would take just 23 framed bytes, a stronger control for most of these graphs.",
        "Add the bitmap and charge a selector. Test direct neighbourhood queries on graphs near the crossover.",
        "path", "URO-82"),
    "URO-95": (
        "How much of the grid does a query need?", "Evaluate every centre", "Propagate demand",
        "Four corner answers needed only 12 reductions instead of 512. Requesting the full grid still needed 512. The four queries together saved 1,260 reductions.",
        "Each requested centre depends on up to three horizontal partial sums and counts. Working backwards identifies which partial results to compute and share. The count excludes planning and memory costs. An empty neighbourhood stays distinct from a valid zero.",
        "Measure planning time and peak memory as the requested area grows. Compare with a direct scan over small regions.",
        "full", "URO-134"),
    "URO-101": (
        "How far should we difference a residual?", "Zero or one pass", "Up to four passes",
        "The quadratic and cubic blocks each reached 21 bytes, at depths two and three respectively. Together they supplied all 375 bytes saved.",
        "Successive differences reduce the degree of a polynomial until the residual is constant. The decoder also needs the starting value of each pass. On the step, sizes climbed from 23 to 31 bytes, so both searches kept the original encoding.",
        "Try non-polynomial signals with small errors and record the extra search work for every rejected depth.",
        "step", "URO-116"),
    "URO-116": (
        "Can the first bad step hide a better result?", "Stop at the first setback", "Try all five depths",
        "The wider search saved 397 bytes across six blocks. On the fourth-degree example, size rose from 188 to 233 bytes before falling to 29.",
        "The greedy rule stops on a tie or a loss. The perturbed cubic tied at 264 bytes for its first three choices, then reached 26. Checking every depth took 30 frame trials against 18 for early stopping.",
        "Try one extra step after a setback and measure missed savings and search time on fresh traces.",
        "degree_4", "URO-101"),
    "URO-121": (
        "Can the second channel be an operation on the first?", "Store both channels", "Also try a rule",
        "A complement saved 231 bytes and a scaled, offset channel with small edits saved 228. The direct encoding won the selection on the other four pairs.",
        "The rule multiplies the first channel by one of four scales, adds an offset and wraps at 256. The frame includes the first channel, both parameters and exact corrections. Even on a duplicate, the best rule used 289 bytes against 288 for direct coding.",
        "Test the same rule bank on unfamiliar channel pairs and include the cost of fetching or losing an external reference.",
        "duplicate", "URO-123"),
    "URO-123": (
        "Can two channels be blended and separated exactly?", "Separate channels", "Midpoint and difference",
        "Both channels returned exactly. Blending saved 157 bytes on complements but added 30 on the odd-period pair. The net saving was 129 bytes.",
        "A signed wrapped difference and a midpoint retain enough information to undo the blend. The decoder subtracts the same rounded half-difference before restoring the second value. This changes which repeated patterns the byte coder can see.",
        "Test 16-bit values near wraparound and rounding boundaries. Compare the fixed blend with a paid selector that can keep the original channels.",
        "odd_period", "URO-124"),
    "URO-124": (
        "Can reordering alone change compression?", "One channel at a time", "Alternate channels",
        "Interleaving saved three bytes on the odd-period pair. It cost 232 more on the duplicate and 230 more on the ramp. The six pairs grew by 459 bytes.",
        "The byte counts stay fixed. Alternating the two halves of a duplicate turns one long repeated block into adjacent identical pairs. On the odd-period example the same operation rebuilds the original 31-byte cycle.",
        "Sweep the interleaving width and period. Compare the cost of signalling a layout with the benefit on previously unseen pairs.",
        "duplicate", "URO-121"),
    "URO-134": (
        "Can a decoder answer a query as it reads?", "Rebuild then scan", "Count and sum while decoding",
        "Both paths produced identical counts and sums for values of at least 128. Across six blocks the fused path reduced logical byte visits from 4,608 to 1,536.",
        "Each input byte restores one value. Updating the aggregates immediately avoids writing and rereading a 256-byte buffer per block. The count omits frame validation and gives no physical I/O or timing measurement.",
        "Request several different thresholds from each block. Measure when keeping a decoded buffer beats repeated reconstruction.",
        "noise", "URO-95"),
}
