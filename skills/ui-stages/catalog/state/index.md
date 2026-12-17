# ui-state catalog

Stage 4 (ui-state). One line per entry; open an entry only when its summary fits.

- [nextjs-server-component-fetch](nextjs-server-component-fetch.md): An async page awaits fetch or the database directly.
- [nextjs-streaming-suspense-skeleton](nextjs-streaming-suspense-skeleton.md): Wrap only the slow component in Suspense with a skeleton.
- [nextjs-loading-file-loading](nextjs-loading-file-loading.md): loading.tsx is the Suspense fallback for the page and children of its segment.
- [nextjs-server-action-form](nextjs-server-action-form.md): A 'use server' function passed to form action receives FormData.
- [react-use-action-state-server-action-errors](react-use-action-state-server-action-errors.md): useActionState returns [state, formAction, isPending].
- [react-use-optimistic](react-use-optimistic.md): useOptimistic(value) shows a temporary value inside an action.
- [react-suspense-skeleton](react-suspense-skeleton.md): Suspense shows its fallback while children read a promise with use or lazy.
- [tanstack-query-basic-states](tanstack-query-basic-states.md): status is pending, error or success.
- [tanstack-query-optimistic-cache](tanstack-query-optimistic-cache.md): onMutate cancels queries, snapshots the cache and writes the new value.
- [tanstack-query-mutation-states](tanstack-query-mutation-states.md): isPending, isError, isSuccess and isIdle describe a mutation.
- [tanstack-query-pagination-keep-previous](tanstack-query-pagination-keep-previous.md): Page in the key plus keepPreviousData keeps the old page visible.
- [tanstack-query-infinite-pagination](tanstack-query-infinite-pagination.md): initialPageParam and getNextPageParam drive fetchNextPage.
- [tanstack-query-retry-error](tanstack-query-retry-error.md): Failed queries retry three times with exponential backoff by default.
- [tanstack-query-polling-refetch-interval](tanstack-query-polling-refetch-interval.md): refetchInterval (number or function) refetches on a timer.
- [tanstack-query-defaults-stale-time](tanstack-query-defaults-stale-time.md): Data is stale at once, and refetches on window focus and reconnect.
- [react-hook-form-register-handle-submit](react-hook-form-register-handle-submit.md): useForm returns register, handleSubmit and formState.errors.
- [react-hook-form-zod-resolver](react-hook-form-zod-resolver.md): Pass resolver: zodResolver(schema) to useForm.
- [react-hook-form-form-state](react-hook-form-form-state.md): formState is a proxy: read what you need; isSubmitting is true while the submit is pending.
- [zod-safeparse-result](zod-safeparse-result.md): safeParse returns { success, data } or { success, error }; z.infer gives the type from the schema.
- [zod-error-flatten-field-errors](zod-error-flatten-field-errors.md): z.flattenError(error) gives formErrors and fieldErrors (name to messages).
- [zod-refine-coerce-cross-field](zod-refine-coerce-cross-field.md): z.coerce turns form strings into numbers or dates.
- [nextjs-url-search-params-hook](nextjs-url-search-params-hook.md): useSearchParams gives a read-only URLSearchParams.
- [nextjs-url-search-params-page-prop](nextjs-url-search-params-page-prop.md): A page receives searchParams as a promise.
- [mdn-url-search-params-build](mdn-url-search-params-build.md): new URLSearchParams(init), get, set, delete, append and toString percent-encode for you.
- [mdn-sse-event-source](mdn-sse-event-source.md): new EventSource(url) opens a one-way text/event-stream.
- [whatwg-sse-ready-state-reconnect](whatwg-sse-ready-state-reconnect.md): readyState is CONNECTING, OPEN or CLOSED.
- [mdn-aria-busy-loading](mdn-aria-busy-loading.md): aria-busy=true tells assistive tech the region is changing, so it waits; set false when done.
- [mdn-role-status-empty-state](mdn-role-status-empty-state.md): role=status is a polite live region for advisory text such as Loading or No results.
- [mdn-role-alert-error-state](mdn-role-alert-error-state.md): role=alert is assertive and atomic: it interrupts.
- [react-error-boundary-class](react-error-boundary-class.md): A class with getDerivedStateFromError returns the fallback state.
- [nextjs-error-file-error-boundary](nextjs-error-file-error-boundary.md): error.tsx wraps the segment's page and children in an error boundary.
- [shadcn-skeleton-placeholder](shadcn-skeleton-placeholder.md): Skeleton is a pulsing block.
- [shadcn-empty-state](shadcn-empty-state.md): Empty, EmptyHeader, EmptyTitle, EmptyDescription and EmptyContent compose an empty view with an action.
- [shadcn-form-react-hook-form-zod](shadcn-form-react-hook-form-zod.md): useForm with zodResolver.
