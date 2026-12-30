# admission and process-ownership probes

these observations informed the internal architecture choice. they are bounded implementation experiments on the development macOS environment, not formal proofs or compiler acceptance results.

## candidate-controlled imports

premise: a pinned checker pathname suffices even when its working directory and Python startup context refer to the candidate.

a disposable Git fixture contained an accepted legacy ADR. its candidate changed that frozen record and added `argparse.py` that printed a marker and exited successfully. the caller supplied `PYTHONPATH=.`. the mandatory checker ran from the candidate directory.

observed output:

```text
candidate_frozen_edit_verified_ready= True
mandatory_adr_stdout= candidate imported as admission dependency
command_status= 0
```

the premise was false. the correction must isolate judge context and dependencies, not merely pin the checker file.

later direct CLI observations showed that env could restore candidate lookup through either a cwd change or an explicit Python startup assignment, despite the outer trusted cwd and inherited-environment sanitization. those are direct context selectors, not arbitrary descendants. cwd changes must use the trusted-relative plan field; explicit Python startup assignments must fail closed at the same boundary that removes inherited settings.

## nested write protection

identical nested `sandbox-exec` profiles returned status `0`. a nested profile with added or different protected roots returned status `71`:

```text
sandbox-exec: sandbox_apply: Operation not permitted
```

the direct consumer suite could therefore pass while the same suite failed under the verifier's own immutable-input gate. the failed gate retained 31 failures from 80 cases. this was not evidence that write protection should be disabled.

a separate probe created a read-only disk image, attached it read-only, and attempted to change a contained file. the write failed with `Read-only file system`; the image was then detached. that alternative works for the tested operation but adds mount lifecycle machinery. a run-owned launcher was selected to preserve protection for nested checks without mounting every fixture.

## owned process groups

an exact-candidate gate later reported its checks passed but emitted this cleanup failure:

```text
PermissionError: [Errno 1] Operation not permitted
```

its handler could stop a group on success, in `finally`, and during launcher teardown. the leader could already have been reaped. the traceback established failed cleanup, not that a process-group ID had actually been reused.

a native `waitid` probe confirmed that a non-reaping wait can preserve an exited leader and stop a surviving descendant while retaining exit status `7`. a subsequent focused run showed that signaling an owned zombie-only group can still return `EPERM` on Darwin. non-reaping observation alone was insufficient.

a live-leader supervisor probe then covered both a completed command with no surviving descendants and a completed command with a surviving descendant. the supervisor remained alive until its owner stopped the group and reaped it once. both cases preserved command status `7` without suppressing `EPERM`.

## nested run ownership

a subsequent exact-candidate gate passed the mandatory ADR operation and all ten documentation/interface checks. its frozen consumer suite passed the ADR cases, then reported `FAIL` for the nested handler-failure case and later reached the suite timeout before completing. the outer command reported:

```text
required process cleanup failed: unsupported operand type(s) for +: 'float' and 'dict'
```

the fixture had deliberately supplied a malformed timeout through a nested broker client. the inherited launcher had no separate run completion barrier and retained the error in its outer global failure list. a protocol error is not itself proof of a failed process-group cleanup. the correction must model per-run ownership and exercise an actual owned cleanup failure, not preserve a test that merely pins this private error plumbing.

this attempt was rejected. neither a larger timeout nor ignoring the global error establishes nested cleanup-before-readiness.

## Markdown structure

premise: removing code-like text before extracting links preserves Markdown meaning.

an actual checker accepted a raw HTML href ``missing`foo`.md`` when only the decoy `missing.md` existed. the stripping step removed the backticks and their contents inside the attribute. escaped backticks also hid live Markdown links. these are grammar-boundary failures, not missing filename exclusions.

a CommonMark parser prototype preserved the complete raw HTML attribute and emitted a live link for the escaped-delimiter example. the implementation therefore uses parser tokens rather than a second delimiter scanner. only validated ADR-main metadata is removed: a separate probe showed that guessing at a supporting document's leading `---` block could discard a real broken link.

stock parsing also distinguished reference definitions after a blank line from reference-looking paragraph text. making definitions interrupt paragraphs would split a genuine multiline code span in a control case. the draft fixtures were corrected to contain actual definitions; no compatibility dialect was added. existing explicit undefined-reference and duplicate-definition checks remain repository policy.

## HTML text and template contexts

a maintained HTML5 parser prototype produced no hyperlink nodes for `textarea`, self-closing non-void text containers, `title`, `xmp`, `iframe`, `plaintext`, `select`, or Markdown links rendered inside a text container. ordinary HTML and Markdown hyperlinks remained nodes. matching angle brackets alone therefore cannot establish a predecessor reference.

html5lib 1.1 lacks template insertion modes. a repaired heading could leave its apparent template subtree, so skipping descendants by repaired ancestry was insufficient. a lexical stack of both HTML and foreign templates was also wrong: closing SVG can implicitly remove its foreign template, leaving a genuine outside anchor incorrectly marked inert. the selected boundary tracks only HTML inert scope and delegates foreign element lifetime and namespace to the parser's actual open-element tree. Markdown heading structure and reference-definition rules remain authoring policy; a consumed heading does not create an anchor. parsing does not execute scripts or establish CSS visibility.

a selectolax/Lexbor 1.0.2 alternative correctly kept repaired template content out of active queries. however, its tested `svg|a`, `html|a`, and `math|a` queries all returned HTML, SVG, and MathML anchors without distinction. its tested public node API did not supply namespace identity. adopting that interface would require a second namespace model to preserve the hyperlink policy, so it was not selected.

compatible html5lib-modern 1.2 and tinyhtml5 2.0.0 prototypes retained the same template-repair gap. html5-parser 0.5.1 handled the template examples after building lxml against matching libxml2, but its tested API left noscript links active without a scripting-mode selector. none removed the need for context modeling under the chosen boundary.

ordinary responsive images also name resources outside `href` and `src`. the selected resource registry includes srcset candidates, preload image candidates, video posters and object data in their element contexts. srcset follows the standard URL/descriptor tokenizer: commas inside a URL are not list separators. bounded CLI cases cover missing and present local files, descriptor recovery, inert contexts and namespace controls. these resource fields do not satisfy a predecessor hyperlink.

a document's first active HTML base changes where those relative references point. ordinary CLI cases place the files beneath the base directory rather than the source directory, check fragments against the base target, and require the main predecessor hyperlink to resolve locally under that same context. the model retains source provenance for diagnostics while carrying a distinct local or external base; a synthetic base filename need not exist. first-base precedence, inert/foreign controls and repository path-policy negatives remain part of the proof.

## physical path identity

on the development APFS volume, case variants referred to the same file while resolved lexical containment reported them outside the checkout. a path-spelling check cannot establish a physical boundary. casefolding is not the correction: a case-sensitive filesystem can contain distinct paths with those spellings. physical safety identity must remain separate from lookup spelling and component order.

## retained context and relative transports

verification and landing must not give the same retained ADR judge different documented inputs. an ordinary external-checker case kept different caller homes and workflow-path overrides, then compared the checker's retained private-home/path assertions and output across both invocations. restoring the caller's home before landing would hide the mismatch rather than prove the contract.

Git also interprets a relative local transport through its command context. ordinary bare-remote cases placed a competing repository relative to a different launcher directory. task-relative Git context selected the intended named push URL for advertisement, fetch, publication and readback; later-descendant and uncertain-readback recovery used that same target without a second publication.

that context alone does not freeze URL meaning: Git can apply push-only or ordinary prefix rewrites when a URL is passed back to it. a bounded ordinary configuration prototype resolved the effective push endpoint, then used a generated command-scope named transport with an explicit push URL and one literal rewrite binding. chained push-only and ordinary rewrite cases agreed on read/publication, including an endpoint pathname containing `=`, while non-target repositories stayed unchanged. no task remote/config mutation or caller-configuration snapshot was needed. command-scope remotes appear in Git's remote listing, while `remote get-url` treats them as unconfigured; the selected interface must respect that distinction. raw URL settings are checked through Git's NUL-framed configuration interface before consuming that formatted listing, so control bytes cannot masquerade as additional rows. unrelated URL listings are not retained or logged.

## URL shape and publication identity

raw HTML URL input loses leading and trailing C0/space and embedded tab/newline characters before percent decoding. encoded `%20` still identifies a space in a filename. base, hyperlink and resource references share this boundary; Python's URL splitting alone does not provide the complete HTML input rule. network-path references remain external even with extra leading slashes. scheme-less absolute filesystem-looking inputs remain forbidden by repository authoring policy, including under an external base.

URL segments are not Git path components. retain empty intermediate segments and encoded-separator segment boundaries through relative dot resolution, then project the result to Git components. a bounded native WHATWG `URL` experiment resolved base `assets//` with `../notes.html` to `assets/notes.html`; an extra slash is a segment that `..` can remove. repository authoring rules still reject local absolute paths and traversal above the repository rather than silently clamping.

a selected named remote's custom transport behavior must not disappear when binding its literal endpoint. this increment rejects named `uploadpack`, `receivepack`, proxy, VCS, server-option and mirror overrides before publication, rather than executing different semantics or copying caller configuration into a journal. ordinary authentication and global transport settings remain in effect.

a directory-form ADR URL must resolve to a tree before directory README and fragment rules apply. keeping trailing-directory information in the URL model is insufficient if the final object check discards it. ordinary file links and directory README links remain valid; adding `/` to a file cannot make it a predecessor hyperlink.

literal transport spelling is not local repository identity. recovery records retain task-anchored physical local paths, the selected Git directory and its shared common directory when available, separately from the effective URL used for transport. resolved common-directory filesystem objects determine whether two resolved targets are the same repository; locator overlap cannot merge distinct resolved repositories. renaming that directory does not create a new repository identity. only unavailable selection uses possible locator aliases as fallback evidence, so loss of readback does not erase the uncertain attempt. equivalent relative, absolute, file-URI and symlink locators must not repeat publication. Git's repository-entry rules, rather than ancestor discovery, select that Git directory: try `path/.git`, `path`, `path.git/.git`, then `path.git`. validate directories directly, and stop at the first regular-file candidate even if its Git-file contents are invalid. keep lookup order until selection; only then canonicalize the selected directory. Git also expands a leading tilde through its path-value parser. the [upstream selection routine](https://github.com/git/git/blob/v2.54.0/setup.c#L1757-L1815) defines this ordering.

the retained Git file-transport probe ignored authority spelling, including `localhost` and another hostname, but treated raw `?` and `#` suffixes as pathname bytes rather than web URL query or fragment components. recovery identity follows those Git semantics, not browser URL normalization. genuinely different local repositories remain different targets.

## evidence boundaries

the implementation run retained detailed transcripts and temporary probe files separately. this note preserves the relevant setup, observations, and reasons so the architecture decision does not depend on those temporary paths surviving. final implementation evidence belongs to the exact candidate's verification record; successful probes alone do not establish that the shipped implementation satisfies the contract.
