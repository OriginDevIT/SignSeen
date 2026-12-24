/**
 * The support address, printed as plain text or as a mailto link.
 *
 * The email_off markers tell Cloudflare's Email Address Obfuscation
 * to leave the address untouched. Without them, a Cloudflare-proxied
 * deployment serves encoded cfemail markup in place of the address,
 * React hydrates against markup it did not render, and the page
 * throws a hydration error (#456). The markers wrap the whole anchor
 * for the link form because the obfuscator also rewrites mailto
 * hrefs.
 */
export default function SupportEmail({ link = false }: { link?: boolean }) {
  return (
    <span
      dangerouslySetInnerHTML={{
        __html: link
          ? '<!--email_off--><a href="mailto:hello@support.getsignseen.com">hello@support.getsignseen.com</a><!--/email_off-->'
          : "<!--email_off-->hello@support.getsignseen.com<!--/email_off-->",
      }}
    />
  );
}
