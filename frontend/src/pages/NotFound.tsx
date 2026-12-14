import { Link } from 'react-router-dom';
import Page from '../components/Page';
import PageHeader from '../components/PageHeader';

export default function NotFound() {
  return (
    <Page>
      <PageHeader
        eyebrow="404"
        title="Page not found"
        description="The page you requested does not exist or has moved."
      />
      <div>
        <Link to="/" className="outline-btn">
          Back to Home
        </Link>
      </div>
    </Page>
  );
}
